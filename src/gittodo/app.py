"""Élément de barre des menus : badge, menu détaillé, rafraîchissement périodique."""

from __future__ import annotations

import sys
import threading
import traceback
from dataclasses import replace
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

import objc
from Cocoa import (
    NSAppearanceNameAqua,
    NSAppearanceNameDarkAqua,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSAttributedString,
    NSBaselineOffsetAttributeName,
    NSBezierPath,
    NSBundle,
    NSColor,
    NSCompositingOperationSourceOver,
    NSCursor,
    NSEvent,
    NSEventModifierFlagCommand,
    NSEventModifierFlagOption,
    NSFont,
    NSFontAttributeName,
    NSFontWeightLight,
    NSFontWeightMedium,
    NSFontWeightRegular,
    NSFontWeightSemibold,
    NSForegroundColorAttributeName,
    NSImage,
    NSImageLeft,
    NSImageSymbolConfiguration,
    NSImageSymbolScaleSmall,
    NSMakeRange,
    NSMakeRect,
    NSMakeSize,
    NSMenu,
    NSMenuItem,
    NSMutableAttributedString,
    NSMutableParagraphStyle,
    NSObject,
    NSParagraphStyleAttributeName,
    NSPasteboard,
    NSPasteboardTypeString,
    NSRunLoop,
    NSRunLoopCommonModes,
    NSScreen,
    NSSound,
    NSStatusBar,
    NSTextAttachment,
    NSTimer,
    NSURL,
    NSVariableStatusItemLength,
    NSWorkspace,
    NSZeroRect,
)
from PyObjCTools import AppHelper

from . import IDENTITY_TINT, branches, launchagent, shortcuts
from . import help as manual
from .avatars import BAR_SIZE, SIZE as AVATAR_SIZE, Avatars
from .chimes import Bell
from .config import CONFIG_PATH, Config
from .engine import OWNERS_AWAITED, build_items, now, summarize, summarize_closed, unread_resolved
from .formatting import ago, countdown, segments, since, spell, truncate
from .github import KEYCHAIN_SERVICE, GitHub, GitHubError, covered, service_status, signature_of, store_token
from .models import GROUPS, ORDER, Item, Kind, Person, Snapshot
from .state import State, acquire_single_instance, log_error, write_status

BUNDLE_ID = "fr.jsebire.gittodo"
TICK_SECONDS = 1.0
# Sous ce reste de quota GraphQL, on espace les requêtes plutôt que de tomber en erreur.
QUOTA_FLOOR = 800
THROTTLED_SECONDS = 120
# Après un échec, on attend au moins ça avant de retenter, même sans consigne de l'API.
RETRY_FLOOR = 30
# Au-delà de ce silence, l'app le dit au lieu d'afficher des données périmées en silence.
FROZEN_AFTER = 120.0
# Un cycle qui ne rend jamais la main : au-delà, on relâche le drapeau de force.
STUCK_AFTER = 90.0
# Une note douce de vibraphone, fabriquée par scripts/sons.py.
CHIME_PATH = Path(__file__).with_name("nouveau.wav")
# Lignes d'un message qui attend : sur une PR fermée, elles la font relire au-delà de sa fenêtre.
WAITING_KINDS = (Kind.MESSAGES_TO_ANSWER, Kind.REPLIES_TO_CHECK, Kind.RESOLVED_THREADS)
# Balayage unique des clôturées, au premier passage sur ton identité : profondeur et pages lues.
# Mesuré à 26 s et 204 points pour 328 PR, d'où son propre fil.
SWEEP_DAYS = 180
SWEEP_PAGES = 8
MAX_ROWS_PER_GROUP = 15
# Toutes les images font la même largeur : le badge ne tremble pas pendant l'animation.
SPINNER_FRAMES = ("◐", "◓", "◑", "◒")
SPINNER_INTERVAL = 0.13
# Largeur du texte d'une ligne, en points. Titre, métadonnées et route s'y ajustent, mesurés dans
# leur police : le menu prend la largeur de sa ligne la plus large, et une coupe comptée en
# caractères laissait du vide à droite des lignes en petits caractères.
LINE_WIDTH = 560.0
# Échelle typographique : un rôle, une taille, un seul endroit pour la changer.
TITLE_FONT = 13.0
META_FONT = 11.0
ROUTE_FONT = 10.0
HEADER_FONT = 10.0
BAR_FONT = 12.0
# Glyphes SF, du plus large (barre des menus) au plus étroit (pastilles dans le texte).
GLYPH_BAR = 15.0
GLYPH_ROW = 14.0
GLYPH_HEADER = 12.0
# Icônes de chrome (titres de section, pied de menu) : petites et en trait fin. Elles repèrent
# la ligne sans venir concurrencer son texte.
CHROME_GLYPH = 11.0
# Remontée optique des icônes de chrome. AppKit centre la boîte de l'image dans la ligne, alors
# que l'encre d'un texte en capitales monte plus haut qu'elle ne descend : mesuré au pixel sur le
# menu réel, l'icône tombait 0,75 à 2,25 pt sous le centre visuel du titre.
CHROME_LIFT = 1.75
# Marge de gauche commune aux icônes de chrome et aux vignettes des lignes : la même constante
# pour les deux, sinon les deux colonnes se désaligneraient au premier réglage de l'une.
LEFT_MARGIN = 6.0
GLYPH_CHIP = 10.0
# Largeur minimale d'une part de la barre d'accès rapide : en deçà, le libellé ne dit plus rien.
SHORTCUT_MIN = 84.0
# Glyphe de la ligne du trajet : un cran sous celui des pastilles, comme sa police.
GLYPH_ROUTE = 9.0
# Étiquette de texte (« conflit ») et pastille de comptage : même primitive, deux géométries.
TAG_HEIGHT, TAG_RADIUS, TAG_PADDING = 13.0, 3.0, 10.0
# Pastille de comptage : le rayon vaut la moitié de la hauteur, donc un chiffre seul y tient
# dans un cercle parfait. Monter la police impose de monter la hauteur avec elle, sinon le
# chiffre touche le bord.
COUNT_HEIGHT, COUNT_RADIUS, COUNT_PADDING = 11.0, 5.5, 4.0
LABEL_FONT = 9.0
COUNT_FONT = 9.0
# Recouvrement de la pastille sur la photo : franc, pour qu'elle dépasse à peine et laisse le
# texte se rapprocher de la vignette.
COUNT_OVERLAP = 8.0
# Sources de données, et ce qu'une panne de chacune fausse dans le menu. C'est ce texte que
# lit quelqu'un qui voit le cône de chantier et se demande à quoi il ne peut pas se fier.
SOURCES = {
    "pull_requests": ("PR et conversations", "tout est figé, rien n'est à jour"),
    "api": ("API GitHub", "elle ne répond plus, même à une requête minimale"),
    "notifications": ("boîte des non-lues", "une mention peut manquer"),
    "mentions": ("sujets des mentions", "une mention fermée peut rester affichée"),
    "branches": ("branches distantes", "les branches peuvent être périmées"),
    "closed": ("suivi des PR clôturées", "une clôture ou un message tardif peut manquer"),
    "code_owners": ("règles CODEOWNERS", "le bouclier peut manquer"),
    "closed_owners": ("règles CODEOWNERS des clôturées", "le bouclier peut manquer sur une PR close"),
    "people": ("annuaire de l'organisation", "« voir en tant que » est incomplet"),
}
# Triangle d'avertissement posé à la place de la pastille de comptage : le rouge de la pastille
# compte ce qu'il y a à faire, celui-ci dit que le compte lui-même n'est pas fiable.
ALERT_SIZE = 14.0
# Anneau de progression autour de la photo dans la barre. La barre fait 22 pt de haut : 21 pt
# de diamètre extérieur laissent un demi-point de marge de chaque côté, et un trait fin suffit
# à le lire sans manger la photo.
RING_SIZE = 21.0
RING_WIDTH = 1.5
# Le remplissage avance par pas d'une seconde : inutile de redessiner plus souvent que le tic.
RING_STEPS = 60
# Dilution de la gouttière de l'anneau, sous la portion déjà écoulée.
RING_TRACK_ALPHA = 0.28
# Trois niveaux, du moins au plus grave, avec le mot qui titre la section et la couleur du
# triangle. Le niveau croise nos propres échecs et la gravité annoncée par GitHub.
LEVELS = {
    "attention": ("DONNÉES INCOMPLÈTES", "systemYellowColor"),
    "alerte": ("GITHUB RÉPOND MAL", "systemOrangeColor"),
    "critique": ("GITHUB EN PANNE", "systemRedColor"),
    # Rien ne cloche chez GitHub : il manque un token, et c'est à l'utilisateur de le poser.
    "réglage": ("TOKEN MANQUANT", "systemYellowColor"),
}
# Gravité officielle de githubstatus.com traduite dans nos niveaux.
OFFICIAL = {"critical": "critique", "major": "critique", "minor": "alerte"}
# La page d'état est relue rarement, et seulement quand quelque chose échoue déjà.
SERVICE_REFRESH = 120.0
# Ce qu'on écrit quand il n'y a pas de code HTTP à montrer.
CODES = {
    "quota": "quota épuisé",
    "panne": "erreur serveur",
    "refus": "refusé",
    "réseau": "réseau injoignable",
    "réglage": "aucun token",
    "erreur": "erreur",
}
META_SEPARATOR = " · "
# Place de chaque rôle de segment des métadonnées, en points : plancher et plafond, du plus
# important au moins important. Sans bornes, le segment passe entier : dépôt et numéro, délai. Les
# autres entrent dans cet ordre tant que leur plancher tient (ou leur texte entier, s'il est plus
# court), puis grandissent dans le même ordre jusqu'à leur plafond : la place que l'un n'utilise pas
# va aux suivants, et ce qui reste encore va à ceux que leur plafond a coupés. La personne passe
# d'abord, puisqu'elle dit à qui est le visage, et son plancher garde son nom lisible (« réponse
# attendue de @jori… »). Puis l'état d'une branche, puis
# l'acteur d'une clôture, dont la pastille d'état dit déjà le geste ; le texte libre des autres
# lignes (pannes, variantes ⌥ et ⌘) ferme la liste. Le délai est le segment que l'œil cherche en
# premier sur une ligne qui attend : il prend la couleur de la pastille de la ligne, pour que le
# compte et l'ancienneté se lisent d'un même coup d'œil.
SEGMENTS: dict[str, tuple[float, float] | None] = {
    "key": None,
    "delay": None,
    "who": (150.0, 200.0),
    "note": (120.0, LINE_WIDTH),
    "closure": (105.0, 160.0),
    "text": (80.0, LINE_WIDTH),
}
RANKS = {role: rank for rank, role in enumerate(SEGMENTS)}
# Compléments : ils n'entrent que dans la place que laissent les autres, servis jusqu'à leur
# plafond. L'acteur d'une clôture, que la pastille d'état dit déjà, ne rogne jamais la personne.
EXTRAS = frozenset({"closure"})

# Respiration entre la vignette et le texte : le titre d'un élément de menu démarre juste après
# la colonne d'image, sans marge propre, et les avatars y touchaient presque les lettres.
FACE_GAP = 3.0
# Place réservée à la pastille de comptage, occupée ou non : la zone de tête garde ainsi la même
# largeur d'une ligne à l'autre, et le texte ne se déplace pas quand un compte apparaît. Elle
# reste courte parce que la pastille mord franchement sur la photo, à la façon d'un badge, et
# vaut le débord d'un compte à deux chiffres, qui est le plus large qu'une ligne porte en usage.
COUNT_RESERVE = 6.0
# Pile de visages : décalage, nombre maximum affiché, et cercle de séparation.
STACK_STEP = 12.0
STACK_MAX = 3
# Cercle de séparation de la pile : un nom à lui, sinon il écrase RING_WIDTH plus haut et
# l'anneau de progression se retrouve peint à la largeur de la pile.
STACK_RING = 1.2
# Couleurs d'état de GitHub, la claire puis la sombre : le vert de l'ouverture, le gris du draft,
# le violet du merge et le rouge de la fermeture sans merge. Reprendre les siennes plutôt que les
# couleurs système fait qu'une ligne du menu dit la même chose, dans la même teinte, que la PR
# sur github.com.
GITHUB_COLOURS = {
    "githubOpenColor": ((0x1A, 0x7F, 0x37), (0x3F, 0xB9, 0x50)),
    "githubDraftColor": ((0x59, 0x63, 0x6E), (0x91, 0x98, 0xA1)),
    "githubMergedColor": ((0x82, 0x50, 0xDF), (0xA3, 0x71, 0xF7)),
    "githubClosedColor": ((0xCF, 0x22, 0x2E), (0xF8, 0x51, 0x49)),
}
APPEARANCES = [NSAppearanceNameAqua, NSAppearanceNameDarkAqua]


def _colour(name: str):
    """Couleur nommée : celles de GitHub d'abord, sinon la couleur système homonyme.

    Une seule résolution pour toutes les teintes du menu, ce qui permet de nommer une couleur
    de GitHub partout où on nommait déjà une couleur système. Le fournisseur dynamique est
    interrogé par AppKit au moment du dessin, donc ces couleurs suivent le passage clair/sombre
    exactement comme les couleurs système, sans recalcul de notre part.
    """
    pair = GITHUB_COLOURS.get(name)
    if pair is None:
        return getattr(NSColor, name)()

    def resolve(appearance):
        red, green, blue = pair[appearance.bestMatchFromAppearancesWithNames_(APPEARANCES) == NSAppearanceNameDarkAqua]
        return NSColor.colorWithSRGBRed_green_blue_alpha_(red / 255, green / 255, blue / 255, 1.0)

    return NSColor.colorWithName_dynamicProvider_(name, resolve)


def _symbol(name: str, size: float):
    image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if image is None:
        return None
    image.setTemplate_(True)
    image.setSize_(NSMakeSize(size, size))
    return image


_BOXED: dict[tuple, object] = {}


def _boxed_symbol(name: str, size: float = AVATAR_SIZE, tinted: bool = False):
    """Symbole centré dans un carré de la taille d'un avatar, pour aligner les textes.

    `tinted` l'aplatit dans la couleur du texte : un template ne se compose pas, il
    ressortirait noir sur fond sombre dès qu'on pose une pastille dessus. La couleur est
    résolue sous l'apparence effective de l'application, celle que suit le menu, sans quoi
    un dessin hors fenêtre la résoudrait à l'envers et le symbole disparaîtrait. Le résultat
    n'est donc pas mis en cache, le menu étant de toute façon reconstruit à chaque ouverture.
    """
    if not tinted and (name, size) in _BOXED:
        return _BOXED[(name, size)]
    glyph = min(GLYPH_ROW, size)
    symbol = _symbol(name, glyph)
    if symbol is None:
        return None
    canvas = NSImage.alloc().initWithSize_(NSMakeSize(size, size))
    offset = (size - glyph) / 2

    def paint():
        drawn = symbol
        if tinted:
            drawn = symbol.imageWithSymbolConfiguration_(
                NSImageSymbolConfiguration.configurationWithPaletteColors_([NSColor.labelColor()])
            )
        canvas.lockFocus()
        drawn.drawInRect_fromRect_operation_fraction_(
            NSMakeRect(offset, offset, glyph, glyph), NSZeroRect, NSCompositingOperationSourceOver, 1.0
        )
        canvas.unlockFocus()

    NSApplication.sharedApplication().effectiveAppearance().performAsCurrentDrawingAppearance_(paint)
    if tinted:
        return canvas
    canvas.setTemplate_(True)
    _BOXED[(name, size)] = canvas
    return canvas


_CHROME: dict[str, object] = {}


def _capped(count, more: bool) -> str:
    """Un compte, suivi d'un « + » quand il touche son plafond et qu'il en reste derrière."""
    return f"{count}+" if more else str(count)


def _chrome_symbol(name: str, tint: str = ""):
    """Symbole de chrome : trait fin, petite taille, précédé de la marge de gauche.

    La marge se fait en dessinant le glyphe dans une image plus large que lui, la position dans
    un menu n'étant pas réglable autrement. Sans teinte l'image reste un gabarit, donc AppKit
    continue de la teinter avec le texte, y compris en blanc sur une ligne survolée.

    `tint` la peint dans une couleur fixe : les titres de section prennent celle de l'app, celui
    des pannes prend celle de son niveau. Ces lignes ne sont jamais survolées, rien ne viendra
    donc contredire leur couleur.
    """
    # Une teinte est cuite dans les pixels : sans l'apparence dans la clé, un passage
    # clair/sombre garderait l'ancienne couleur jusqu'au redémarrage. Sans teinte l'image reste
    # un gabarit, qu'AppKit reteint lui-même : la même dans les deux apparences.
    skin = str(NSApplication.sharedApplication().effectiveAppearance().name()) if tint else ""
    key = (name, tint, skin)
    if key not in _CHROME:
        symbol = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
        if symbol is None:
            return None
        canvas = None

        def paint() -> None:
            nonlocal canvas
            thin = symbol.imageWithSymbolConfiguration_(
                NSImageSymbolConfiguration.configurationWithPointSize_weight_scale_(
                    CHROME_GLYPH, NSFontWeightLight, NSImageSymbolScaleSmall
                )
            )
            if tint:
                thin = thin.imageWithSymbolConfiguration_(
                    NSImageSymbolConfiguration.configurationWithPaletteColors_([_colour(tint)])
                )
            span = thin.size()
            # Image plus haute que le glyphe, glyphe dessiné vers le haut : centrer cette image
            # revient à remonter le glyphe de CHROME_LIFT.
            canvas = NSImage.alloc().initWithSize_(
                NSMakeSize(span.width + LEFT_MARGIN, span.height + 2 * CHROME_LIFT)
            )
            canvas.lockFocus()
            thin.drawInRect_fromRect_operation_fraction_(
                NSMakeRect(LEFT_MARGIN, 2 * CHROME_LIFT, span.width, span.height),
                NSZeroRect,
                NSCompositingOperationSourceOver,
                1.0,
            )
            canvas.unlockFocus()

        NSApplication.sharedApplication().effectiveAppearance().performAsCurrentDrawingAppearance_(paint)
        # Un gabarit se laisse teinter par AppKit ; une image déjà peinte doit garder sa couleur.
        canvas.setTemplate_(not tint)
        _CHROME[key] = canvas
    return _CHROME[key]


_LABELS: dict[tuple, object] = {}


def _red_label(text: str, height: float, radius: float, padding: float, font: float = LABEL_FONT, tint: str = "systemRedColor"):
    """Texte blanc sur fond plein : la seule chose d'une ligne qui doive crier.

    Dessiné en image plutôt qu'en texte coloré, parce que c'est le fond qui le rend
    repérable d'un coup d'œil dans une liste, comme les labels de GitHub. Une seule
    primitive pour l'étiquette de texte et pour la pastille de comptage, à la géométrie près.
    """
    # La couleur de fond est une couleur système : elle se résout sous l'apparence courante et
    # se retrouve cuite dans les pixels. Sans l'apparence dans la clé, un passage clair/sombre
    # garderait l'ancienne teinte jusqu'au redémarrage.
    skin = str(NSApplication.sharedApplication().effectiveAppearance().name())
    key = (text, height, radius, padding, font, tint, skin)
    if key not in _LABELS:
        glyph = _run(text, font, color=NSColor.whiteColor(), weight=NSFontWeightSemibold)
        measured = glyph.size()
        width = max(height, measured.width + padding)
        canvas = NSImage.alloc().initWithSize_(NSMakeSize(width, height))

        def paint() -> None:
            canvas.lockFocus()
            _colour(tint).setFill()
            NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(0, 0, width, height), radius, radius
            ).fill()
            glyph.drawAtPoint_(((width - measured.width) / 2, (height - measured.height) / 2))
            canvas.unlockFocus()

        NSApplication.sharedApplication().effectiveAppearance().performAsCurrentDrawingAppearance_(paint)
        _LABELS[key] = canvas
    return _LABELS[key]


# Le compte secondaire porte la couleur de l'app : c'est le seul des deux qui puisse être teinté
# sans mentir, le rouge disant l'urgence. Il reste distinct du jaune et de l'orange des
# avertissements, et il ne disparaît pas sur une ligne survolée.
# Le suivi des PR clôturées porte le violet dont GitHub colore un merge, pas celui de l'app :
# la pastille de la barre, les nombres de la ligne et l'état de la PR disent ainsi la même chose
# dans la même teinte. L'identité de l'app, elle, reste sur les titres de section et l'anneau.
SECOND_TINT = "githubMergedColor"


def _count_pill(count: str, tint: str):
    return _red_label(count, COUNT_HEIGHT, COUNT_RADIUS, COUNT_PADDING, COUNT_FONT, tint)


def _bar_image(face, red: str, purple: str, level: str, size: float):
    """Photo, et jusqu'à trois marques dans trois coins qui ne se disputent jamais la place.

    Le compte rouge en haut à droite, le compte violet en bas à gauche, l'avertissement en haut
    à gauche : chacun déborde de son côté sans masquer les autres. Les comptes restent donc
    lisibles pendant une panne — c'est le triangle qui dit qu'ils datent, pas leur absence.

    L'avertissement partage la colonne de gauche avec le compte violet : il se limite à la
    hauteur qui reste au-dessus de lui, pour ne jamais mordre sur un chiffre.
    """
    if face is None:
        return None
    top_right = _count_pill(red, "systemRedColor") if red else None
    bottom_left = _count_pill(purple, SECOND_TINT) if purple else None
    room = size - (COUNT_HEIGHT + 1.0 if bottom_left is not None else 0.0)
    top_left = _alert_symbol(level, min(ALERT_SIZE, room)) if level else None
    if top_right is None and bottom_left is None and top_left is None:
        return face
    inner = face.size().width
    right = top_right.size().width - COUNT_OVERLAP if top_right else 0.0
    left = max(
        bottom_left.size().width - COUNT_OVERLAP if bottom_left else 0.0,
        top_left.size().width - COUNT_OVERLAP if top_left else 0.0,
    )
    width = left + inner + right
    canvas = NSImage.alloc().initWithSize_(NSMakeSize(width, size))
    canvas.lockFocus()
    face.drawInRect_fromRect_operation_fraction_(
        NSMakeRect(left, 0, inner, size), NSZeroRect, NSCompositingOperationSourceOver, 1.0
    )
    for mark, corner in ((top_right, "haut-droite"), (bottom_left, "bas-gauche"), (top_left, "haut-gauche")):
        if mark is None:
            continue
        span = mark.size()
        x = width - span.width if corner == "haut-droite" else 0.0
        y = 0.0 if corner == "bas-gauche" else size - span.height
        mark.drawInRect_fromRect_operation_fraction_(
            NSMakeRect(x, y, span.width, span.height), NSZeroRect, NSCompositingOperationSourceOver, 1.0
        )
    canvas.unlockFocus()
    return canvas


def _with_count(base, count: str, size: float, tint: str = "systemRedColor"):
    """Pastille de comptage en débord à droite de l'image, façon badge d'application.

    En débord plutôt que posée dessus : elle ne cache alors aucun visage, et la largeur
    supplémentaire ne coûte rien à la mise en page du menu.
    """
    if base is None or not count:
        return base
    pill = _count_pill(count, tint)
    span = pill.size()
    inner = base.size().width
    width = inner + span.width - COUNT_OVERLAP
    canvas = NSImage.alloc().initWithSize_(NSMakeSize(width, size))
    canvas.lockFocus()
    base.drawInRect_fromRect_operation_fraction_(
        NSMakeRect(0, 0, inner, size), NSZeroRect, NSCompositingOperationSourceOver, 1.0
    )
    pill.drawInRect_fromRect_operation_fraction_(
        NSMakeRect(width - span.width, size - span.height, span.width, span.height),
        NSZeroRect,
        NSCompositingOperationSourceOver,
        1.0,
    )
    canvas.unlockFocus()
    return canvas


def _alert_symbol(level: str, size: float):
    """Triangle d'avertissement plein dans la couleur du niveau, point d'exclamation en blanc.

    Deux couleurs de palette : avec une seule, le symbole est rempli d'un bloc et le point
    d'exclamation disparaît. Ces teintes sont fixes, donc insensibles au thème.
    """
    glyph = _symbol("exclamationmark.triangle.fill", size)
    if glyph is None:
        return None
    tint = _colour(LEVELS.get(level, LEVELS["alerte"])[1])
    painted = glyph.imageWithSymbolConfiguration_(
        NSImageSymbolConfiguration.configurationWithPaletteColors_([NSColor.whiteColor(), tint])
    )
    if painted is None:
        return glyph
    # `imageWithSymbolConfiguration_` rend une image à la taille naturelle du symbole et oublie
    # celle qu'on avait posée : sans la reprendre ici, demander onze points n'a aucun effet et le
    # triangle vient mordre sur le compte voisin. La hauteur commande, la largeur suit, pour que
    # le glyphe ne soit pas écrasé.
    natural = painted.size()
    if natural.height:
        painted.setSize_(NSMakeSize(size * natural.width / natural.height, size))
    return painted


def _with_ring(face, fraction: float, size: float = RING_SIZE):
    """Photo entourée d'un anneau qui se remplit dans le sens horaire jusqu'au prochain cycle.

    Les couleurs sont résolues sous l'apparence effective de l'application : un dessin hors
    fenêtre les résoudrait à l'envers, et l'anneau disparaîtrait sur une barre claire.
    """
    if face is None:
        return None
    inner = size - 2 * (RING_WIDTH + 0.5)
    canvas = NSImage.alloc().initWithSize_(NSMakeSize(size, size))
    middle = size / 2

    def paint():
        canvas.lockFocus()
        face.drawInRect_fromRect_operation_fraction_(
            NSMakeRect(middle - inner / 2, middle - inner / 2, inner, inner),
            NSZeroRect,
            NSCompositingOperationSourceOver,
            1.0,
        )
        radius = (size - RING_WIDTH) / 2
        # L'anneau porte la couleur de l'app : c'est le repère le plus visible de la barre, et
        # il ne dit rien d'autre que « c'est moi qui compte le temps ». La gouttière est la même
        # teinte très diluée, pour que le tour complet se devine même à zéro.
        tint = _colour(IDENTITY_TINT)
        track = NSBezierPath.bezierPathWithOvalInRect_(
            NSMakeRect(RING_WIDTH / 2, RING_WIDTH / 2, size - RING_WIDTH, size - RING_WIDTH)
        )
        track.setLineWidth_(RING_WIDTH)
        tint.colorWithAlphaComponent_(RING_TRACK_ALPHA).setStroke()
        track.stroke()
        if fraction > 0:
            arc = NSBezierPath.bezierPath()
            # Départ à midi, dans le sens horaire : c'est le sens d'un cadran.
            arc.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
                (middle, middle), radius, 90.0, 90.0 - 360.0 * min(1.0, fraction), True
            )
            arc.setLineWidth_(RING_WIDTH)
            tint.setStroke()
            arc.stroke()
        canvas.unlockFocus()

    NSApplication.sharedApplication().effectiveAppearance().performAsCurrentDrawingAppearance_(paint)
    return canvas


def _spinner_image(frame: str, size: float):
    """Compteur animé dessiné dans la même boîte que l'anneau, pour que l'élément ne saute pas.

    Dans la couleur de l'app, comme l'anneau qu'il remplace le temps d'une lecture : c'est le
    même signal, il ne change pas de teinte en cours de route.
    """
    glyph = NSAttributedString.alloc().initWithString_attributes_(
        frame,
        {
            NSFontAttributeName: NSFont.monospacedDigitSystemFontOfSize_weight_(13.0, NSFontWeightMedium),
            NSForegroundColorAttributeName: _colour(IDENTITY_TINT),
        },
    )
    span = glyph.size()
    canvas = NSImage.alloc().initWithSize_(NSMakeSize(size, size))
    canvas.lockFocus()
    glyph.drawAtPoint_(((size - span.width) / 2, (size - span.height) / 2))
    canvas.unlockFocus()
    return canvas


def _stack(faces, size: float):
    """Visages décalés vers la droite, cerclés pour rester distincts là où ils se chevauchent.

    Le cercle est d'un gris moyen plutôt que de la couleur du fond : la ligne survolée passe
    en bleu, un contour couleur de fond y trahirait la découpe.
    """
    if len(faces) < 2:
        return faces[0] if faces else None
    canvas = NSImage.alloc().initWithSize_(NSMakeSize(size + (len(faces) - 1) * STACK_STEP, size))
    canvas.lockFocus()
    for index, face in enumerate(faces):
        box = NSMakeRect(index * STACK_STEP, 0, size, size)
        face.drawInRect_fromRect_operation_fraction_(box, NSZeroRect, NSCompositingOperationSourceOver, 1.0)
        NSColor.colorWithWhite_alpha_(0.55, 0.85).setStroke()
        ring = NSBezierPath.bezierPathWithOvalInRect_(box)
        ring.setLineWidth_(STACK_RING)
        ring.stroke()
    canvas.unlockFocus()
    return canvas


ROW_ZONE = LEFT_MARGIN + AVATAR_SIZE + COUNT_RESERVE + FACE_GAP


def _padded(image, left: float = LEFT_MARGIN, right: float = FACE_GAP):
    """Zone de tête d'une ligne, de largeur fixe, contenu calé après la marge de gauche.

    Largeur imposée pour que toutes les lignes se ressemblent, quoi qu'elles portent : une
    photo, un triangle, une icône, avec ou sans pastille. Seule une pile de plusieurs visages
    la dépasse, puisqu'elle a besoin de cette place pour exister.
    """
    if image is None or left + right <= 0:
        return image
    span = image.size()
    width = max(ROW_ZONE, span.width + left + right)
    canvas = NSImage.alloc().initWithSize_(NSMakeSize(width, span.height))
    canvas.lockFocus()
    image.drawInRect_fromRect_operation_fraction_(
        NSMakeRect(left, 0, span.width, span.height), NSZeroRect, NSCompositingOperationSourceOver, 1.0
    )
    canvas.unlockFocus()
    # Un gabarit doit le rester : sinon AppKit cesse de le teinter avec le texte.
    canvas.setTemplate_(image.isTemplate())
    return canvas


def _row_image(content, size: float = AVATAR_SIZE):
    """Zone de tête d'une ligne : toujours la même largeur, contenu centré dedans.

    Avatar, triangle d'alerte ou simple symbole passent par ici, sans quoi chacun se collerait
    où bon lui semble dans la colonne d'image et les textes des lignes ne partiraient plus du
    même endroit.
    """
    if content is None:
        return None
    span = content.size()
    if abs(span.width - size) > 0.5 or abs(span.height - size) > 0.5:
        canvas = NSImage.alloc().initWithSize_(NSMakeSize(size, size))
        canvas.lockFocus()
        content.drawInRect_fromRect_operation_fraction_(
            NSMakeRect((size - span.width) / 2, (size - span.height) / 2, span.width, span.height),
            NSZeroRect,
            NSCompositingOperationSourceOver,
            1.0,
        )
        canvas.unlockFocus()
        canvas.setTemplate_(content.isTemplate())
        content = canvas
    return _padded(content)


def _face(avatars, urls, symbol: str, count: str = "", size: float = AVATAR_SIZE, tint: str = "systemRedColor"):
    """Vignette de gauche : les personnes concernées, et le compte de ce qu'elles attendent.

    Plusieurs personnes sur une même action donnent une pile décalée, la première à avoir
    parlé devant. Le compte ne dépend pas des photos : une ligne sans portrait garde son
    nombre, c'est lui qui dit ce qu'il y a à faire.
    """
    if isinstance(urls, str):
        urls = (urls,)
    faces = [image for image in (avatars.image(url, size) for url in tuple(urls)[:STACK_MAX] if url) if image]
    base = _stack(faces, size) or _boxed_symbol(symbol, size, tinted=bool(count))
    return _padded(_with_count(base, count, size, tint))


def _attachment(image, offset: float):
    holder = NSTextAttachment.alloc().init()
    holder.setImage_(image)
    piece = NSMutableAttributedString.alloc().initWithAttributedString_(
        NSAttributedString.attributedStringWithAttachment_(holder)
    )
    piece.addAttribute_value_range_(NSBaselineOffsetAttributeName, offset, NSMakeRange(0, piece.length()))
    return piece


def _chip_run(chips, tint: str | None = None, font: float = META_FONT, glyph: float = GLYPH_CHIP):
    """Pastilles d'état inline : icône SF + nombre.

    Celles qui portent un nombre décomposent la pastille de la ligne : elles prennent sa
    couleur, glyphe et nombre ensemble, pour qu'on voie du premier coup d'œil de quoi le compte
    est fait. Une pastille peut aussi nommer sa propre couleur, ce dont se sert l'état d'une PR
    clôturée pour reprendre celle de GitHub. Les drapeaux d'état, eux, restent dans le gris des
    métadonnées.

    La configuration de palette laisse AppKit résoudre la couleur au dessin, donc les icônes
    suivent le passage clair/sombre sans être recalculées.
    """
    grey = NSColor.secondaryLabelColor()
    accent = _colour(tint) if tint else None
    run = NSMutableAttributedString.alloc().init()
    for name, label, *own in chips:
        image = _symbol(name, glyph)
        if image is None:
            continue
        strong = bool(own) or bool(label and accent is not None)
        colour = _colour(own[0]) if own else (accent if strong else grey)
        tinted = image.imageWithSymbolConfiguration_(
            NSImageSymbolConfiguration.configurationWithPaletteColors_([colour])
        )
        # L'écart précède chaque pastille sauf la première : après la dernière, AppKit ne le
        # dessine pas, mais il compterait dans la place prise, au détriment des métadonnées.
        if run.length():
            run.appendAttributedString_(_run("   ", font))
        run.appendAttributedString_(_attachment(tinted, -1.0))
        if label:
            run.appendAttributedString_(
                _run(f" {label}", font, color=colour, weight=NSFontWeightMedium if strong else None)
            )
    return run


def _run(text: str, size: float, color=None, weight=None, paragraph=None):
    """Fragment de texte : tout le style du menu passe par ici, une seule fois par rôle."""
    attributes = {
        NSFontAttributeName: (
            NSFont.systemFontOfSize_(size) if weight is None else NSFont.systemFontOfSize_weight_(size, weight)
        )
    }
    if color is not None:
        attributes[NSForegroundColorAttributeName] = color
    if paragraph is not None:
        attributes[NSParagraphStyleAttributeName] = paragraph
    return NSAttributedString.alloc().initWithString_attributes_(text, attributes)


# Le menu se reconstruit à chaque ouverture avec presque les mêmes textes et les mêmes pastilles :
# sur 75 lignes, mesurer sans mémoire coûtait 35 ms de plus par ouverture pour la coupe en points,
# et 11 ms pour les pastilles, des images que la mise en page traite lentement.
@lru_cache(maxsize=8192)
def _width(text: str, size: float, weight=None) -> float:
    return _run(text, size, weight=weight).size().width


@lru_cache(maxsize=1024)
def _chips_width(chips, tint=None, font=META_FONT, glyph=GLYPH_CHIP) -> float:
    return _chip_run(chips, tint, font, glyph).size().width


def _clip(text: str, width: float, size: float, weight=None) -> str:
    """Texte coupé à une largeur en points, mesuré dans sa police."""
    if _width(text, size, weight) <= width + 0.5:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if _width(text[:middle].rstrip() + "…", size, weight) <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "…"


def _shares(needs: list[float], roles: list[str], room: float, gap: float) -> list[float | None]:
    """Largeur de chaque segment selon `SEGMENTS` et `EXTRAS`, None pour un segment qui n'a pas la place.

    Les segments entrent par ordre d'importance tant que leur plancher tient, ou leur texte entier
    s'il est plus court, puis grandissent dans le même ordre jusqu'à leur plafond. Les compléments
    n'entrent qu'ensuite, dans la place qui reste : ils ne rognent jamais un segment plus important.
    Ce qui reste encore va, dans le même ordre, à ceux que leur plafond a coupés.
    """
    bounds = [SEGMENTS[role] for role in roles]
    lows = [need if bound is None else min(need, bound[0]) for need, bound in zip(needs, bounds)]
    caps = [need if bound is None else min(need, bound[1]) for need, bound in zip(needs, bounds)]
    order = sorted(range(len(needs)), key=lambda i: RANKS[roles[i]])
    widths: dict[int, float] = {}
    for index in order:
        fits = sum(widths.values()) + lows[index] + gap * len(widths) <= room
        if roles[index] not in EXTRAS and (bounds[index] is None or fits):
            widths[index] = lows[index]
    left = room - gap * (len(widths) - 1) - sum(widths.values())

    def grow(limits: list[float]) -> None:
        nonlocal left
        for index in sorted(widths, key=lambda i: RANKS[roles[i]]):
            give = min(limits[index] - widths[index], max(0.0, left))
            widths[index] += give
            left -= give

    grow(caps)
    for index in order:
        if roles[index] in EXTRAS and lows[index] + gap <= left:
            widths[index] = lows[index]
            left -= lows[index] + gap
            grow(caps)
    grow(needs)
    return [widths.get(index) for index in range(len(needs))]


def _meta_run(detail, tint: str | None, lead: str, trailing: str, paragraph, room: float):
    """Métadonnées ajustées à la place que leur laissent l'étiquette et les pastilles.

    Le délai prend la couleur de la pastille quand il y en a une. Le reste de la ligne,
    séparateurs compris, garde le gris des métadonnées : c'est le contraste avec ce gris qui fait
    ressortir l'ancienneté, pas la couleur en elle-même.
    """
    grey = NSColor.secondaryLabelColor()
    accent = _colour(tint) if tint else None
    styled = [
        (text, accent, NSFontWeightMedium) if accent is not None and role == "delay" else (text, grey, None)
        for role, text in detail
    ]
    widths = _shares(
        [_width(text, META_FONT, weight) for text, _, weight in styled],
        [role for role, _ in detail],
        room - _width(lead, META_FONT) - _width(trailing, META_FONT),
        _width(META_SEPARATOR, META_FONT),
    )
    run = NSMutableAttributedString.alloc().init()
    run.appendAttributedString_(_run(lead, META_FONT, color=grey, paragraph=paragraph))
    shown = [(piece, width) for piece, width in zip(styled, widths) if width is not None]
    for index, ((text, colour, weight), width) in enumerate(shown):
        if index:
            run.appendAttributedString_(_run(META_SEPARATOR, META_FONT, color=grey, paragraph=paragraph))
        run.appendAttributedString_(
            _run(_clip(text, width, META_FONT, weight), META_FONT, color=colour, weight=weight, paragraph=paragraph)
        )
    if trailing:
        run.appendAttributedString_(_run(trailing, META_FONT, color=grey, paragraph=paragraph))
    return run


def _rich(
    title: str,
    detail,
    is_new: bool = False,
    chips=(),
    route: str = "",
    tag: str = "",
    tint: str | None = None,
    guarded: str = "",
):
    """Ligne complète : titre, ligne de métadonnées, puis trajet de branche.

    Trois niveaux de lecture, toujours dans le même ordre et les mêmes tailles, pour que
    l'œil trouve la même information à la même place sur toutes les lignes de toutes
    les sections. `detail` est un texte, ou des segments (rôle, texte) qui se partagent la
    largeur.
    """
    if isinstance(detail, str):
        detail = segments(("text", detail))
    paragraph = NSMutableParagraphStyle.alloc().init()
    paragraph.setLineSpacing_(1.0)
    weight = NSFontWeightMedium if is_new else NSFontWeightRegular
    text = NSMutableAttributedString.alloc().init()
    text.appendAttributedString_(
        _run(
            _clip(("● " if is_new else "") + title, LINE_WIDTH, TITLE_FONT, weight),
            TITLE_FONT,
            weight=weight,
            paragraph=paragraph,
        )
    )
    badges = _chip_run(chips, tint) if chips else None
    room = LINE_WIDTH - (_chips_width(chips, tint) if chips else 0.0)
    if detail:
        if tag:
            label = _red_label(tag, TAG_HEIGHT, TAG_RADIUS, TAG_PADDING)
            text.appendAttributedString_(_run("\n", META_FONT, paragraph=paragraph))
            text.appendAttributedString_(_attachment(label, -2.0))
            room -= label.size().width
        text.appendAttributedString_(
            _meta_run(detail, tint, "  " if tag else "\n", "   " if chips else "", paragraph, room)
        )
    if badges:
        text.appendAttributedString_(badges)
    if route or guarded:
        text.appendAttributedString_(_run("\n", ROUTE_FONT, paragraph=paragraph))
        room = LINE_WIDTH
        # Le bouclier tient la ligne du trajet, parce qu'une review obligatoire protège la
        # branche visée et non la PR. Jaune, sinon il se perdait dans le gris du trajet : plein
        # tant que le code owner n'a pas approuvé, vide et coché une fois qu'il l'a fait.
        if guarded:
            shield = "shield.fill" if guarded == OWNERS_AWAITED else "checkmark.shield"
            mark = ((shield, "", "systemYellowColor"),)
            text.appendAttributedString_(_chip_run(mark, font=ROUTE_FONT, glyph=GLYPH_ROUTE))
            room -= _chips_width(mark, font=ROUTE_FONT, glyph=GLYPH_ROUTE) + _width(" ", ROUTE_FONT)
        text.appendAttributedString_(
            _run(
                (" " if guarded else "") + _clip(route, room, ROUTE_FONT),
                ROUTE_FONT,
                color=NSColor.tertiaryLabelColor(),
                paragraph=paragraph,
            )
        )
    return text


def _header(text: str, tint: str = IDENTITY_TINT):
    """Titre de section : petit, gras, en capitales, dans la couleur de l'app.

    Coloré en entier, icône et texte : c'est la ligne qui structure le menu, donc la meilleure
    place pour dire quelle app on a ouverte. La section des pannes prend la couleur de son
    niveau — là, l'alerte passe devant l'identité.
    """
    return _run(text, HEADER_FONT, color=_colour(tint), weight=NSFontWeightSemibold)


def _note(text: str):
    """Ligne de service (état, avertissement, décompte) : même taille que les métadonnées."""
    return _run(text, META_FONT, color=NSColor.secondaryLabelColor())


class GitTodoApp(NSObject):
    def init(self):
        self = objc.super(GitTodoApp, self).init()
        if self is None:
            return None
        self.cfg = Config.load()
        self.cfg_mtime = self.config_mtime()
        self.state = State()
        self.state.scope = self.cfg.view_as or ""
        self.client = GitHub(self.cfg)
        self.client.known = {pr_id: frozenset(sources) for pr_id, sources in self.state.known.items()}
        if self.state.known_for:
            self.client.known_for = (self.state.known_for[0], *(tuple(pair) for pair in self.state.known_for[1:]))
        self.avatars = Avatars()
        self.people: tuple[Person, ...] = ()
        self.snapshot = Snapshot(items=[])
        self.rows = {}
        self.fetching = False
        self.status_item = None
        self.menu = None
        self.timer = None
        self.spinner_timer = None
        self.spinner_frame = 0
        self.show_spinner = False
        self.menu_open = False
        self.footer_item = None
        self.footer_rows, self.footer_active = [], []
        self.bell = Bell()
        # Balayage profond des clôturées : en cours, puis son résultat jusqu'à ce qu'il entre.
        self.sweeping, self.sweep, self.sweep_merged = False, None, False
        self.ding = NSSound.alloc().initWithContentsOfFile_byReference_(str(CHIME_PATH), True)
        self.shortcut_row = None
        self.hover_timer = None
        self.shown = None
        self.help_window = None
        self.signature = ""
        self.last_full = None
        self.branches = []
        self.branches_at = None
        self.branches_busy = False
        # Dernier balayage connu par identité : rebasculer doit être immédiat, pas coûter
        # une minute d'attente le temps d'un nouveau balayage.
        self.branch_cache: dict[str, tuple[list, object]] = {}
        self.notifications: list = []
        self.notifications_at = None
        self.notifications_limit = ""
        self.closures: list = []
        self.closures_at = None
        self.closures_limit: list[str] = []
        # Sources actuellement dégradées : le triangle et sa section en vivent.
        self.health: dict[str, dict] = {}
        self.bar_shown = (0, False, "", 0)
        # Date du cycle en cours : un cycle déclaré bloqué est abandonné, mais son fil
        # continue de tourner. Sans cette date, sa réponse tardive écraserait le cycle
        # qui a pris sa suite.
        self.fetch_epoch = 0
        self.fetch_local = threading.local()
        # Dernière gravité annoncée par GitHub, et quand on l'a demandée.
        self.service: tuple[str, str] = ("", "")
        self.service_at = None
        self.fetch_started = None
        self.shown_step = -1
        return self

    # --- cycle de vie ---------------------------------------------------

    def applicationDidFinishLaunching_(self, notification):
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        self.status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        self.status_item.button().setImagePosition_(NSImageLeft)
        self.menu = NSMenu.alloc().init()
        self.menu.setDelegate_(self)
        self.status_item.setMenu_(self.menu)
        self.render()
        self.timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
            TICK_SECONDS, self, "tick:", None, True
        )
        # Modes communs : le décompte continue d'avancer quand le menu est ouvert.
        NSRunLoop.currentRunLoop().addTimer_forMode_(self.timer, NSRunLoopCommonModes)
        NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            self, "wake:", "NSWorkspaceDidWakeNotification", None
        )
        self.start_fetch()

    def tick_(self, timer):
        # Garde-fou : un cycle qui ne rend jamais la main bloquerait tous les suivants.
        if self.fetching and self.fetch_started and (now() - self.fetch_started).total_seconds() > STUCK_AFTER:
            log_error("cycle bloqué au-delà du délai : drapeau relâché de force")
            # Le fil est abandonné, pas tué : on change de date pour que sa réponse tardive
            # soit ignorée au lieu d'écraser le cycle qui prend sa suite.
            self.fetch_epoch += 1
            self.fetching = False
        self.maybe_refresh_branches()
        if self.menu_open:
            # Menu ouvert : on le reconstruit dès que son contenu change, pour ne pas
            # obliger à le refermer. Sans changement, seul le décompte bouge — reconstruire
            # à chaque seconde réinitialiserait la ligne survolée.
            if self.contents() != self.shown:
                self.build_menu(self.menu)
            else:
                self.update_footer()
        # L'anneau avance seul : on ne repeint que la barre, et seulement quand le pas change.
        if self.cfg.show_refresh_ring and self.ring_step() != self.shown_step:
            self.shown_step = self.ring_step()
            self.repaint_ring()
        if self.countdown() <= 0:
            self.start_fetch()

    @objc.python_method
    def read_closures(self) -> list:
        """PR sorties du périmètre ouvert, relues sur leur propre cadence.

        Deux recherches mesurées à 3 points : trop cher pour le cycle de 20 s, dérisoire toutes
        les cinq minutes. Le dernier résultat sert entre deux passages.
        """
        if not self.cfg.show_closed:
            self.closures, self.closures_at, self.closures_limit = [], None, []
            self.clear_incident("closed")
            return []
        age = None if self.closures_at is None else (now() - self.closures_at).total_seconds()
        # Un balayage profond terminé n'attend pas la cadence lente : il entre tout de suite.
        if age is not None and age < max(20, self.cfg.closed_refresh_seconds) and self.sweep is None:
            return self.closures
        try:
            found, _, limit = self.client.fetch_closed(self.cfg.closed_days)
            # Un message resté sans réponse ne s'éteint pas avec le temps : sa PR, sortie des
            # recherches faute d'activité, est relue directement jusqu'à l'acquittement.
            read = {closure.pr.id for closure in found}
            if gone := [pr_id for pr_id in self.state.watched.get(self.state.scope, []) if pr_id not in read]:
                found = found + self.client.fetch_closures(gone)
            # Une app neuve, ou dont l'état a été effacé, ne sait rien des PR déjà sorties de la
            # fenêtre : un balayage unique, plus profond, les retrouve. Seulement pour soi.
            if not self.cfg.view_as and "" not in self.state.swept:
                if self.sweep is None:
                    self.sweep_closed()
                else:
                    read = {closure.pr.id for closure in found}
                    found = found + [closure for closure in self.sweep if closure.pr.id not in read]
                    self.sweep_merged = True
        except GitHubError as exc:
            log_error(f"suivi des clôturées ignoré : {type(exc).__name__}: {exc}")
            self.note_incident("closed", exc)
            return self.closures
        self.clear_incident("closed")
        # Une clôture ne quitte la fenêtre qu'en vieillissant — fermée, ou sans activité, depuis
        # plus de `closed_days` jours : absente d'une lecture qui la couvre encore, elle vient
        # d'une liste partielle de la recherche, et on la garde.
        since = now() - timedelta(days=max(1, self.cfg.closed_days))
        read = {closure.pr.id for closure in found}
        found = found + [
            closure
            for closure in self.closures
            if closure.pr.id not in read and (closure.at >= since or closure.pr.updated_at >= since)
        ]
        # Le bouclier vaut aussi pour une PR close : rendue ou non, la review de code owner se
        # lit sur ses fichiers. Lus une fois par PR, ils ne coûtent qu'à la première lecture.
        try:
            found = self.client.with_closure_owners(found)
            self.clear_incident("closed_owners")
        except GitHubError as exc:
            self.note_incident("closed_owners", exc)
        self.closures, self.closures_at, self.closures_limit = found, now(), limit
        return found

    @objc.python_method
    def sweep_closed(self) -> None:
        """Lance le balayage des clôturées sur SWEEP_DAYS, dans son propre fil.

        Son résultat entre à la lecture suivante des clôturées, sans attendre leur cadence : les PR
        qui portent encore un message en attente passent alors dans la liste surveillée.
        Un échec se retente à la lecture suivante.
        """
        if self.sweeping:
            return
        self.sweeping = True

        def work() -> None:
            try:
                self.sweep = self.client.fetch_closed(SWEEP_DAYS, pages=SWEEP_PAGES)[0]
            except GitHubError as exc:
                log_error(f"balayage des clôturées remis : {type(exc).__name__}: {exc}")
            finally:
                self.sweeping = False

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def note_incident(self, source: str, trouble, kind: str = "") -> None:
        """Retient qu'une source ne répond pas, en gardant la date du premier échec."""
        known = self.health.get(source)
        entry = {
            "status": getattr(trouble, "status", None),
            "kind": kind or getattr(trouble, "kind", "erreur"),
            "message": str(trouble),
            "since": known["since"] if known else now(),
        }
        # Remplacement du dictionnaire entier, jamais modification sur place : il est écrit
        # par le fil de fond pendant que la boucle d'événements dessine le menu. Un rebind est
        # indivisible ; une mutation fait lever « dictionary changed size » en plein parcours,
        # et le menu se retrouve tronqué.
        self.health = {**self.health, source: entry}

    @objc.python_method
    def clear_incident(self, source: str) -> None:
        if source not in self.health:
            return
        self.health = {name: t for name, t in self.health.items() if name != source}
        if not self.health:
            self.service, self.service_at = ("", ""), None

    @objc.python_method
    def ask_service(self) -> None:
        """Gravité officielle, demandée seulement quand quelque chose échoue déjà."""
        if not self.health:
            return
        age = None if self.service_at is None else (now() - self.service_at).total_seconds()
        if age is not None and age < SERVICE_REFRESH:
            return
        self.service, self.service_at = service_status(), now()

    @objc.python_method
    def level(self, health: dict | None = None) -> str:
        """Niveau de gravité : nos propres échecs croisés avec ce qu'annonce GitHub.

        Un quota épuisé ou un refus de droits ne sont pas des pannes de GitHub, quelle que soit
        la source touchée : les données sont figées, mais rien n'est cassé en face. « En panne »
        ne se dit que sur l'annonce officielle d'un incident majeur, ou quand l'API ne répond plus
        même à une requête minimale (`check_api`) : une requête qui échoue alors que celle-ci
        passe vient d'une lenteur de GitHub, qui répond mal, pas d'une panne.
        """
        health = self.health if health is None else health
        if not health:
            return ""
        # Un réglage qui manque n'est une panne de personne : le dire en rouge enverrait
        # chercher chez GitHub ce qui se règle dans la fenêtre des réglages.
        if all(trouble["kind"] == "réglage" for trouble in health.values()):
            return "réglage"
        official = OFFICIAL.get(self.service[0], "")
        broken = {name for name, t in health.items() if t["kind"] in ("panne", "réseau")}
        if official == "critique" or "api" in broken:
            return "critique"
        if broken or official == "alerte":
            return "alerte"
        return "attention"

    @objc.python_method
    def check_api(self, trouble) -> None:
        """Après une erreur serveur, une requête minimale dit si l'API répond encore.

        Elle répond : notre requête a été coupée par une lenteur de GitHub, qui répond mal. Elle
        tombe aussi : l'API est en panne, même si la page d'état ne l'a pas encore annoncé.
        """
        if getattr(trouble, "kind", "") != "panne":
            return
        try:
            self.client.graphql("query { viewer { login } }", {})
        except GitHubError as exc:
            if exc.kind == "panne":
                self.note_incident("api", exc)
                return
        self.clear_incident("api")

    @objc.python_method
    def read_notifications(self, wanted: bool) -> list:
        """Boîte des non-lues, relue sur sa propre cadence et réutilisée entre deux passages.

        Dix appels REST pour la parcourir en entier : à faire rarement, et à garder en mémoire
        le temps que l'auteur des mentions soit résolu une fois pour toutes.
        """
        if not wanted:
            self.notifications, self.notifications_at, self.notifications_limit = [], None, ""
            self.clear_incident("notifications")
            self.clear_incident("mentions")
            return []
        age = None if self.notifications_at is None else (now() - self.notifications_at).total_seconds()
        if age is not None and age < max(20, self.cfg.mention_refresh_seconds):
            return self.notifications
        try:
            found, limit = self.client.fetch_notifications()
        except GitHubError as exc:
            # Source auxiliaire : son échec ne doit pas emporter les données de PR du cycle.
            # On garde le dernier balayage et on réessaiera, sans avancer sa date.
            log_error(f"boîte des non-lues ignorée : {type(exc).__name__}: {exc}")
            self.note_incident("notifications", exc)
            return self.notifications
        self.clear_incident("notifications")
        # L'auteur du sujet mentionné, que l'API des notifications ne donne pas.
        if failed := self.client.resolve_mentions(found):
            self.note_incident("mentions", failed, kind="panne")
        else:
            self.clear_incident("mentions")
        self.notifications, self.notifications_at, self.notifications_limit = found, now(), limit
        return found

    @objc.python_method
    def interval(self) -> int:
        """Rythme demandé, espacé d'office si le quota GraphQL s'épuise.

        Quota déjà dépassé : le reste n'est plus lisible, puisque plus aucune requête ne
        passe. On s'espace sur le seul signal disponible, l'échec lui-même, plutôt que de
        frapper une API qui refuse toutes les trois secondes.
        """
        wanted = max(5, self.cfg.refresh_seconds)
        remaining = self.snapshot.rate_remaining
        if remaining is not None and remaining < QUOTA_FLOOR:
            return max(wanted, THROTTLED_SECONDS)
        if any(trouble["kind"] == "quota" for trouble in self.health.values()):
            return max(wanted, THROTTLED_SECONDS)
        if self.snapshot.error:
            # Un échec ne doit pas relancer un cycle à chaque tick : c'est ce qui entretient un 403.
            return max(wanted, RETRY_FLOOR)
        return wanted

    @objc.python_method
    def frozen_for(self) -> float:
        """Âge de la dernière donnée réelle : au-delà de quelques cycles, c'est une panne."""
        if self.snapshot.fetched_at is None:
            return 0.0
        return (now() - self.snapshot.fetched_at).total_seconds()

    @objc.python_method
    def is_frozen(self) -> bool:
        return self.frozen_for() > max(4 * self.interval(), FROZEN_AFTER)

    @objc.python_method
    def progress(self) -> float:
        """Part du cycle déjà écoulée, entre 0 et 1 — comptée depuis la dernière tentative."""
        if self.snapshot.attempted_at is None:
            return 0.0
        interval = max(1, self.interval())
        return max(0.0, min(1.0, (now() - self.snapshot.attempted_at).total_seconds() / interval))

    @objc.python_method
    def ring_step(self) -> int:
        """Pas d'avancement affiché : redessiner plus finement ne se verrait pas."""
        return int(self.progress() * RING_STEPS)

    @objc.python_method
    def countdown(self) -> int:
        """Temps avant la prochaine tentative, comptée depuis la dernière — réussie ou non.

        Sur `fetched_at`, une panne durable laisse le compteur à zéro en permanence et l'app
        relance un cycle complet à chaque tick, contre une API qui demande justement d'attendre.
        """
        if self.snapshot.attempted_at is None:
            return 0
        return round(self.interval() - (now() - self.snapshot.attempted_at).total_seconds())

    def wake_(self, notification):
        self.start_fetch()

    # --- données -------------------------------------------------------

    @objc.python_method
    def start_fetch(self, spinner: bool = False) -> None:
        if self.fetching:
            return
        self.fetching = True
        self.fetch_started = now()
        self.fetch_epoch += 1
        # Animation quand l'utilisateur attend un contenu : démarrage, bascule d'identité,
        # actualisation manuelle. Pas sur le rafraîchissement automatique, qui ne doit pas
        # faire clignoter la barre toutes les cinq minutes.
        if spinner or self.snapshot.fetched_at is None:
            self.start_spinner()
        self.render()
        threading.Thread(target=self._fetch_worker, args=(self.fetch_epoch,), daemon=True).start()

    @objc.python_method
    def loading(self) -> bool:
        return self.fetching and self.show_spinner

    @objc.python_method
    def start_spinner(self) -> None:
        self.show_spinner = True
        self.spinner_frame = 0
        if self.spinner_timer is None:
            self.spinner_timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
                SPINNER_INTERVAL, self, "spin:", None, True
            )
            # Modes communs : l'animation continue même quand le menu est ouvert.
            NSRunLoop.currentRunLoop().addTimer_forMode_(self.spinner_timer, NSRunLoopCommonModes)

    @objc.python_method
    def stop_spinner(self) -> None:
        self.show_spinner = False
        if self.spinner_timer is not None:
            self.spinner_timer.invalidate()
            self.spinner_timer = None
        self.render()

    def spin_(self, timer):
        if not self.loading():
            self.stop_spinner()
            return
        self.spinner_frame = (self.spinner_frame + 1) % len(SPINNER_FRAMES)
        self.draw_spinner()

    @objc.python_method
    def draw_spinner(self) -> None:
        button = self.status_item.button()
        self.status_item.setLength_(NSVariableStatusItemLength)
        span = RING_SIZE if self.cfg.show_refresh_ring else BAR_SIZE
        button.setImage_(_spinner_image(SPINNER_FRAMES[self.spinner_frame], span))
        self.set_title("")
        who = f" en tant que @{self.snapshot.identity}" if self.snapshot.impersonating else ""
        button.setToolTip_(f"GitTodo — chargement{who}…")

    @objc.python_method
    def config_mtime(self) -> float:
        try:
            return CONFIG_PATH.stat().st_mtime
        except OSError:
            return 0.0

    @objc.python_method
    def reload_config(self) -> None:
        """Prend en compte une édition de config.json sans relancer l'app."""
        mtime = self.config_mtime()
        if mtime and mtime != self.cfg_mtime:
            avant = (self.cfg.closed_days, self.cfg.show_closed)
            searches = self.client._search_variables()
            self.cfg = Config.load()
            self.client.cfg = self.cfg
            if searches != self.client._search_variables():
                # Autres recherches : ni la sonde ni les clôturées gardées ne valent plus.
                self.signature, self.closures, self.closures_at = "", [], None
            self.state.scope = self.cfg.view_as or ""
            self.cfg_mtime = mtime
            # Un réglage change ce que le menu contient : ce qui apparaît n'est pas nouveau.
            self.bell = Bell()
            if avant != (self.cfg.closed_days, self.cfg.show_closed):
                # Le titre de la section annonce la fenêtre réglée : son contenu doit suivre
                # tout de suite, sans attendre la cadence lente.
                self.closures_at = None

    @objc.python_method
    def _fetch_worker(self, epoch: int) -> None:
        """Enveloppe du cycle : le drapeau « en cours » doit retomber quoi qu'il arrive.

        Sans ce `finally`, une exception inattendue laisse l'app figée pour de bon : plus
        aucun cycle ne repart, et l'affichage reste crédible tout en étant périmé.
        """
        self.fetch_local.epoch = epoch
        try:
            self._fetch_once()
        except Exception as exc:
            log_error(f"cycle interrompu : {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
            self.land(self.apply_snapshot, self._failed(f"{type(exc).__name__}: {exc}"))
        finally:
            self.land(self.release_fetch)

    @objc.python_method
    def land(self, apply, *args) -> None:
        """Fait remonter le résultat d'un cycle, refusé s'il n'est plus le cycle en cours.

        Le garde-fou anti-blocage relâche le drapeau sans pouvoir tuer le fil parti : celui-ci
        finit par répondre, longtemps après, et son instantané périmé écraserait le frais en se
        parant d'une date neuve.
        """
        epoch = getattr(self.fetch_local, "epoch", 0)

        def deliver() -> None:
            if epoch == self.fetch_epoch:
                apply(*args)

        AppHelper.callAfter(deliver)

    @objc.python_method
    def release_fetch(self) -> None:
        if self.fetching:
            self.fetching = False
            self.render()

    @objc.python_method
    def _fetch_once(self) -> None:
        self.reload_config()
        # Tout est revalidé au même rythme : une branche supprimée, ou qui vient de recevoir
        # une PR, disparaît au cycle suivant. Seule la découverte de branches *nouvelles*
        # garde sa cadence lente, parce qu'elle coûte vingt fois plus cher.
        self.validate_branches()
        # Sonde à 1 point : inutile de payer la requête complète si rien n'a bougé. Une
        # requête complète est tout de même forcée régulièrement, car certains changements
        # (résolution d'un fil, par exemple) ne modifient pas la date de la PR.
        fresh = self.snapshot.fetched_at is not None and not self.snapshot.error
        stale = max(self.cfg.refresh_seconds, self.cfg.full_refresh_seconds)
        overdue = self.last_full is None or (now() - self.last_full).total_seconds() >= stale
        if fresh and not overdue and self.signature:
            try:
                signature, rate = self.client.fetch_signature()
            except GitHubError as exc:
                snapshot = self._failed(str(exc), exc)
                self.check_api(exc)
                self.land(self.apply_snapshot, snapshot)
                return
            if covered(signature, self.signature):
                self.land(self.touch_snapshot, rate)
                return
        try:
            signature, _ = "", None
            prs, viewer, rate, truncated = self.client.fetch_pull_requests()
            # GitHub ne sollicite les propriétaires qu'à l'ouverture d'une PR : sur un draft,
            # on rejoue CODEOWNERS pour dire le bouclier d'avance. Une panne de ce complément
            # ne coûte que le bouclier, pas le cycle.
            try:
                prs = self.client.with_code_owners(prs)
                self.clear_incident("code_owners")
            except GitHubError as exc:
                self.note_incident("code_owners", exc)
            signature = signature_of({pr.id: pr.updated_at for pr in prs})
            identity = self.cfg.view_as or viewer
            if not self.people:
                self.people = self.known_people(prs, viewer)
            # Les notifications sont celles du token : pas de mentions à la place d'un collègue.
            wants_mentions = self.cfg.include_mentions and identity == viewer
            notifications = self.read_notifications(wants_mentions)
            if self.notifications_limit:
                truncated = truncated + [self.notifications_limit]
            self.clear_incident("pull_requests")
            self.clear_incident("api")
            self.ask_service()
            # Une PR rouverte est lue ouverte : sa clôture gardée en mémoire ne vaut plus.
            opened = {pr.id for pr in prs}
            closures = [closure for closure in self.read_closures() if closure.pr.id not in opened]
            truncated = truncated + self.closures_limit
            items = build_items(prs, notifications, identity, self.cfg, self.branches, closures)
            closed = {closure.pr.id for closure in closures}
            snapshot = Snapshot(
                items=items,
                viewer=viewer,
                identity=identity,
                fetched_at=now(),
                attempted_at=now(),
                rate_remaining=rate,
                truncated=truncated,
                people=self.people,
                watched=tuple(sorted({
                    item.id.split(":")[1]
                    for item in items
                    if item.closed and item.kind in WAITING_KINDS and item.id.split(":")[1] in closed
                })),
            )
        except GitHubError as exc:
            snapshot = self._failed(str(exc), exc)
            self.check_api(exc)
            self.ask_service()
        except Exception as exc:  # une exception ne doit jamais tuer la boucle d'événements
            snapshot = self._failed(f"{type(exc).__name__}: {exc}")
        if not snapshot.error:
            self.signature, self.last_full = signature, now()
        self.land(self.apply_snapshot, snapshot)
        # Les photos arrivent après le badge : le menu est reconstruit à chaque ouverture.
        if not snapshot.error:
            # La photo du compte du token en fait partie, même quand aucune ligne ne la porte :
            # `Avatars.image` ne sert que ce qui est déjà en cache, donc sans ce préchargement un
            # menu vide — un collègue qui n'a rien à faire — reste sans visage dans la barre.
            faces = {
                face for item in snapshot.items for face in (item.avatar, *item.faces)
            } | {person.avatar for person in snapshot.people} | {self.client.viewer_face}
            try:
                self.avatars.prefetch({face for face in faces if face})
            except Exception as exc:
                # Les lignes sont déjà affichées : une panne de photo ne doit pas coûter le cycle.
                log_error(f"photos : {type(exc).__name__}: {exc}")

    @objc.python_method
    def validate_branches(self) -> None:
        if not self.branches:
            return
        try:
            kept = self.client.still_valid(list(self.branches))
        except (GitHubError, OSError) as exc:
            log_error(f"revalidation des branches ignorée : {type(exc).__name__}: {exc}")
            return
        if len(kept) != len(self.branches):
            AppHelper.callAfter(self.prune_branches, kept)

    @objc.python_method
    def prune_branches(self, kept: list) -> None:
        """Retire de l'affichage les branches disparues, sans relancer la découverte."""
        gone = {branch.key for branch in self.branches} - {branch.key for branch in kept}
        self.branches = kept
        identity = self.snapshot.identity or self.snapshot.viewer
        if identity in self.branch_cache:
            self.branch_cache[identity] = (kept, self.branch_cache[identity][1])
        if not gone:
            return
        self.snapshot.items = [
            item for item in self.snapshot.items if item.id.split(":", 1)[-1] not in gone
        ]
        self.render()

    @objc.python_method
    def maybe_refresh_branches(self) -> None:
        """Balayage des branches : son propre thread, sa propre cadence.

        Il dure une vingtaine de secondes ; le mêler au cycle des PR retarderait la liste
        principale, et une panne de son côté ne doit rien emporter.
        """
        if not self.cfg.show_branches or self.branches_busy or not self.snapshot.viewer:
            return
        interval = max(60, self.cfg.branch_refresh_seconds)
        due = self.branches_at is None or (now() - self.branches_at).total_seconds() >= interval
        if not due:
            return
        self.branches_busy = True
        identity = self.snapshot.identity or self.snapshot.viewer
        threading.Thread(target=self._branch_worker, args=(identity,), daemon=True).start()

    @objc.python_method
    def _branch_worker(self, identity: str) -> None:
        try:
            repos = set(self.client.contributed_repos(identity, self.snapshot.viewer))
            repos |= {item.repo for item in self.snapshot.items if "/" in item.repo}
            repos |= set(self.cfg.branch_repos)
            found = branches.orphans(self.client, sorted(repos), identity)
            AppHelper.callAfter(self.apply_branches, identity, found)
            AppHelper.callAfter(self.clear_incident, "branches")
        except Exception as exc:
            log_error(f"branches ignorées : {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
            AppHelper.callAfter(self.note_incident, "branches", exc)
        finally:
            AppHelper.callAfter(self.release_branches)

    @objc.python_method
    def apply_branches(self, identity: str, found: list) -> None:
        # Le balayage dure une vingtaine de secondes : d'ici là, l'identité observée peut
        # avoir changé. Sans ce contrôle, les branches d'un collègue atterrissent chez moi.
        stamp = now()
        self.branch_cache[identity] = (found, stamp)
        if identity != (self.snapshot.identity or self.snapshot.viewer):
            log_error(f"branches de @{identity} mises de côté : identité changée entre-temps")
            return
        self.branches = found
        self.branches_at = stamp

    @objc.python_method
    def release_branches(self) -> None:
        self.branches_busy = False
        if self.branches_at is None:
            self.branches_at = now()  # évite de repartir en boucle après une panne

    @objc.python_method
    def known_people(self, prs, viewer: str) -> tuple[Person, ...]:
        """Membres de l'org ; à défaut, les personnes croisées dans les PR lues."""
        try:
            found = self.client.fetch_people()
            self.clear_incident("people")
        except GitHubError as exc:
            log_error(f"annuaire ignoré : {exc}")
            self.note_incident("people", exc)
            found = []
        if not found:
            # Tout le monde croisé dans les PR lues, pas seulement leurs auteurs : les reviewers
            # sollicités et ceux qui ont écrit en font partie, et sans organisation dans le
            # périmètre c'est la seule matière disponible.
            seen: dict[str, str] = {}
            for pr in prs:
                seen.update(pr.portraits)
            # On ne peut pas observer une équipe — ses recherches ne rendraient rien — ni un
            # bot. Les équipes se reconnaissent au `@` que portent les reviewers sollicités.
            teams = {r.lstrip("@").lower() for pr in prs for r in pr.reviewers if r.startswith("@")}
            skip = teams | self.cfg.ignored() | {viewer.lower()}
            found = [
                Person(login, "", avatar)
                for login, avatar in sorted(seen.items())
                if login.lower() not in skip
            ]
        return tuple(found)

    @objc.python_method
    def _failed(self, message: str, trouble=None) -> Snapshot:
        self.note_incident("pull_requests", trouble if trouble is not None else message)
        log_error(f"cycle en échec : {message}")
        return Snapshot(
            items=self.snapshot.items,
            viewer=self.snapshot.viewer,
            identity=self.snapshot.identity,
            fetched_at=self.snapshot.fetched_at,
            attempted_at=now(),
            rate_remaining=self.snapshot.rate_remaining,
            error=message,
            people=self.people,
        )

    @objc.python_method
    def touch_snapshot(self, rate: int | None) -> None:
        """Rien n'a changé : on remet le compteur à zéro sans toucher aux lignes."""
        self.fetching = False
        self.snapshot = replace(self.snapshot, fetched_at=now(), attempted_at=now(), rate_remaining=rate, error=None)
        self.stop_spinner()

    @objc.python_method
    def apply_snapshot(self, snapshot: Snapshot) -> None:
        self.fetching = False
        expected = self.cfg.view_as or snapshot.viewer
        if snapshot.identity and snapshot.viewer and snapshot.identity != expected:
            # L'identité a changé pendant la requête : on recommence, animation maintenue.
            self.start_fetch(spinner=self.show_spinner)
            return
        self.snapshot = snapshot
        if not snapshot.error:
            self.state.prune(snapshot.items)
            self.state.known = {pr_id: sorted(sources) for pr_id, sources in self.client.known.items()}
            self.state.known_for = list(self.client.known_for)
            # Seules restent surveillées les PR dont un message compte encore : une ligne déjà
            # ouverte, ou masquée jusqu'à la prochaine activité, n'a pas à être relue.
            counting = {item.id.split(":")[1] for item in self.visible() if item.weight}
            self.state.watched = {**self.state.watched, self.state.scope: [pr_id for pr_id in snapshot.watched if pr_id in counting]}
            if self.sweep_merged:
                self.state.swept = [*self.state.swept, ""]
                self.sweep, self.sweep_merged = None, False
            self.state.save()
            if self.bell.feed(self.visible(), snapshot.identity):
                self.chime()
        self.stop_spinner()

    @objc.python_method
    def chime(self) -> None:
        if self.cfg.sounds and self.ding is not None:
            self.ding.stop()
            self.ding.play()

    @objc.python_method
    def person_for(self, login: str) -> Person:
        for person in self.snapshot.people:
            if person.login == login:
                return person
        # L'annuaire est vide sans organisation dans le périmètre, et le périmètre est vide par
        # défaut : la photo du compte du token vient donc de la requête des PR, pas de l'annuaire.
        # Sans ce repli, un utilisateur qui n'a rien réglé n'a pas de photo dans sa barre.
        face = self.client.viewer_face if login == self.snapshot.viewer else ""
        return Person(login, "", face)

    @objc.python_method
    def set_identity(self, login: str | None) -> None:
        self.cfg.view_as = login
        self.cfg.save()
        self.cfg_mtime = self.config_mtime()
        self.state.scope = login or ""
        self.signature = ""  # autre identité : la sonde ne peut pas servir de référence
        self.closures, self.closures_at = [], None  # ni ses clôturées
        # Les branches appartiennent à une personne : garder celles de l'identité précédente
        # les afficherait sous le nom d'une autre. On reprend celles déjà connues pour cette
        # identité — la revalidation du prochain cycle corrigera ce qui a bougé — et on
        # relance de toute façon une découverte.
        known = self.branch_cache.get(login or self.snapshot.viewer)
        self.branches, self.branches_at = known if known else ([], None)
        self.snapshot = Snapshot(
            items=[],
            viewer=self.snapshot.viewer,
            identity=login or self.snapshot.viewer,
            people=self.snapshot.people,
        )
        self.render()
        self.start_fetch()
        self.maybe_refresh_branches()

    @objc.python_method
    def visible(self) -> list[Item]:
        """Ce que le menu montre, avec le suivi des clôturées déjà lues ramené à zéro.

        Au premier passage, tout l'historique est marqué ouvert : sinon un mois de clôtures
        arriverait d'un coup comme autant de nouveautés. Pas ce qui s'écrit dans les fils
        résolus : c'est justement ce qu'on n'a pas vu passer.
        """
        items = []
        for item in self.state.visible(self.snapshot.items):
            # Sur la PR d'autrui, une ligne de fils résolus ne compte que les messages pas encore
            # ouverts, et s'en va quand il n'en reste plus. Sur la mienne, elle attend un acquittement.
            if item.read_on_open:
                item = unread_resolved(item, self.state.unread(item))
            if item:
                items.append(item)
        # Seuls l'histoire et les fils résolus s'éteignent au clic. Un message resté sans
        # réponse sur une PR fermée attend toujours quelque chose de moi : il ne s'éteint
        # qu'une fois répondu ou acquitté, comme sur une PR ouverte.
        histoire = [item for item in items if item.kind is Kind.RECENTLY_CLOSED]
        if histoire and not self.state.knows_closed():
            self.state.mark_opened(histoire)
        return [
            # Le nombre part avec le poids : sur une ligne d'histoire déjà lue il ne décompose
            # plus rien. Les pastilles sans nombre restent, elles disent ce qu'est devenue la PR.
            replace(item, weight=0, chips=tuple(chip for chip in item.chips if not chip[1].isdigit()))
            if item.kind is Kind.RECENTLY_CLOSED and self.state.is_opened(item)
            else item
            for item in items
        ]

    # --- barre des menus ------------------------------------------------

    @objc.python_method
    def render(self) -> None:
        if self.status_item is None:
            return
        if self.loading():
            self.draw_spinner()
            self.status_item.setVisible_(True)
            write_status({"chargement": True, "identite": self.snapshot.identity, **self.geometry()})
            return
        lignes = self.visible()
        count, urgent = summarize(lignes)
        suivi = summarize_closed(lignes)
        # La pastille de la barre ne porte que le nombre. Un « + » y tiendrait sur 8 pt de haut
        # sans se lire, et il resterait allumé en permanence dès que la boîte des non-lues est
        # écrêtée, ce qui est l'état normal d'un compte bruyant : un modificateur toujours vrai
        # n'apprend rien. L'écrêtage est dit dans le menu, qui a la place d'en nommer la source.
        badge = str(count) if count else ""
        # Retenu tel quel pour l'animation de l'anneau : elle repeint chaque seconde et n'a
        # aucune raison de refaire le tri des lignes, ni de perdre le « + » en chemin.
        self.bar_shown = (count, urgent, badge, suivi)
        shown = self.draw_badge(count, urgent, badge, suivi)
        who = f" (vu en tant que @{self.snapshot.identity})" if self.snapshot.impersonating else ""
        tip = f"GitTodo — {count} chose(s) à faire{who}" if count else f"GitTodo — rien à faire{who}"
        if suivi:
            tip += f", {suivi} en violet (PR clôturées, fils résolus)"
        if self.snapshot.error:
            # L'erreur n'encombre pas la pastille : elle est dans le survol et dans le menu.
            tip = f"GitTodo — {truncate(self.snapshot.error, 80)}"
        self.status_item.button().setToolTip_(tip)
        visible = not (self.cfg.hide_when_zero and count == 0 and not suivi and not self.snapshot.error)
        self.status_item.setVisible_(visible)
        write_status(
            {
                "format": self.cfg.badge_style,
                **shown,
                "visible": visible,
                "identite": self.snapshot.identity,
                "actions": count,
                "suivi_closes": suivi,
                "erreur": self.snapshot.error,
                "figé": self.is_frozen(),
                "branches": len(self.branches),
                "branches_maj": self.branches_at.isoformat() if self.branches_at else None,
                "maj": self.snapshot.fetched_at.isoformat() if self.snapshot.fetched_at else None,
                # Géométrie réelle : c'est le seul moyen de savoir si macOS a relégué
                # l'élément hors écran faute de place dans la barre.
                **self.geometry(),
            }
        )

    @objc.python_method
    def repaint_ring(self) -> None:
        """Repeint la seule image de la barre, pour faire avancer l'anneau.

        Passer par `render()` réécrirait le fichier d'état à chaque seconde, pour une image qui
        change d'un degré.
        """
        if self.status_item is None or self.loading():
            return
        # Le compte vient du dernier cycle : le recalculer chaque seconde coûterait deux
        # parcours complets des lignes pour une image qui n'avance que d'un degré.
        self.draw_badge(*self.bar_shown)

    @objc.python_method
    def draw_badge(self, count: int, urgent: bool, badge: str, suivi: int = 0) -> dict:
        """Peint l'élément de la barre et décrit ce qui a été affiché."""
        button = self.status_item.button()
        if self.cfg.badge_style == "avatar":
            photo = self.avatars.image(self.person_for(self.snapshot.identity).avatar, BAR_SIZE)
            if photo is not None:
                # L'anneau est dessiné dès qu'il est activé, même vide : le faire disparaître
                # changerait la largeur de l'élément, et l'icône sauterait à chaque cycle.
                ring = self.cfg.show_refresh_ring
                base = _with_ring(photo, self.progress()) if ring else photo
                span = RING_SIZE if ring else BAR_SIZE
                portrait = _bar_image(
                    base, badge, str(suivi) if suivi else "", self.level(), span
                )
                # Longueur variable : macOS ajoute 16 pt de marge à la longueur demandée,
                # donc imposer une largeur ne fait que l'élargir.
                self.status_item.setLength_(NSVariableStatusItemLength)
                button.setImage_(portrait)
                self.set_title("")
                shown = {"rendu": "photo + pastille", "badge": badge, "compte_secondaire": str(suivi) if suivi else ""}
                if self.health:
                    shown |= {
                        "rendu": "photo + pastille + avertissement",
                        "niveau": self.level(),
                        "github": self.service[1],
                        "degrade": sorted(self.health),
                    }
                return shown
        self.status_item.setLength_(NSVariableStatusItemLength)
        if self.health:
            # Sans photo, l'avertissement devient l'icône elle-même, mais le compte reste à côté :
            # le triangle dit que le nombre date, il ne le remplace pas.
            button.setImage_(_alert_symbol(self.level(), GLYPH_BAR))
            numbered = badge and self.cfg.badge_style != "icon"
            self.set_title(f" {badge}" if numbered else "")
            return {
                "rendu": "avertissement + nombre" if numbered else "avertissement",
                "badge": badge if numbered else "",
                "niveau": self.level(),
                "github": self.service[1],
                "degrade": sorted(self.health),
            }
        if self.snapshot.error or self.is_frozen():
            name = "exclamationmark.triangle"
        elif self.snapshot.impersonating:
            name = "person.crop.circle.fill"
        elif count == 0:
            name = "checkmark.circle"
        elif urgent:
            name = "exclamationmark.triangle.fill"
        else:
            name = "checklist"
        # Le nombre seul est la forme la plus étroite ; l'icône ne revient que s'il n'y a
        # pas de nombre à afficher, pour ne jamais laisser un élément vide (introuvable).
        with_icon = self.cfg.badge_style in ("icon", "icon_count") or not badge
        with_number = self.cfg.badge_style != "icon" and bool(badge)
        image = _symbol(name, GLYPH_BAR) if with_icon else None
        if image is None and not with_number:
            image, with_number = _symbol("checklist", GLYPH_BAR), True
        button.setImage_(image)
        text = ""
        if with_number:
            text = f" {badge}" if image is not None else badge
        self.set_title(text)
        return {"rendu": name if image is not None else "nombre seul", "badge": text.strip()}

    @objc.python_method
    def set_title(self, text: str) -> None:
        self.status_item.button().setAttributedTitle_(
            NSAttributedString.alloc().initWithString_attributes_(
                text,
                {NSFontAttributeName: NSFont.monospacedDigitSystemFontOfSize_weight_(BAR_FONT, NSFontWeightSemibold)},
            )
        )

    @objc.python_method
    def geometry(self) -> dict:
        button = self.status_item.button()
        window = button.window()
        screen = NSScreen.mainScreen().frame().size.width if NSScreen.mainScreen() else 0
        if window is None:
            return {"place_dans_la_barre": "aucune fenêtre", "largeur_ecran": screen}
        frame = window.frame()
        return {
            "x": round(frame.origin.x, 1),
            "largeur_element": round(frame.size.width, 1),
            "largeur_ecran": round(screen, 1),
            "sur_ecran": bool(window.screen() is not None) and frame.origin.x > 0,
        }

    # --- menu -----------------------------------------------------------

    def menuNeedsUpdate_(self, menu):
        self.build_menu(menu)

    def menuWillOpen_(self, menu):
        self.menu_open = True
        # Sondage plutôt que zone de suivi : dans un menu déroulé, `mouseEntered:` n'arrive
        # qu'une fois sur deux — c'est la leçon de la ligne à zones de SpacefillLocalhost.
        if self.hover_timer is None:
            self.hover_timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
                shortcuts.POLL_SECONDS, self, "hover:", None, True
            )
            NSRunLoop.currentRunLoop().addTimer_forMode_(self.hover_timer, NSRunLoopCommonModes)

    def hover_(self, timer):
        """Suit la souris sur la barre rapide : pastille, curseur et infobulle."""
        row = self.shortcut_row
        if row is None:
            return
        zone = row.hovered()
        row.set_hover(zone)
        if zone is None:
            return
        row.setToolTip_(row.tip_of(zone))
        # La boucle de suivi du menu repose la flèche dès qu'elle reprend la main : la main ne
        # tient que réaffirmée à chaque tour.
        (NSCursor.pointingHandCursor() if row.enabled_at(zone) else NSCursor.arrowCursor()).set()

    def menuDidClose_(self, menu):
        self.menu_open = False
        if self.hover_timer is not None:
            self.hover_timer.invalidate()
            self.hover_timer = None
        if self.shortcut_row is not None:
            self.shortcut_row.set_hover(None)
        NSCursor.arrowCursor().set()
        self.footer_item = None
        self.shown = None
        self.state.mark_seen(self.visible())
        self.render()

    @objc.python_method
    def contents(self) -> tuple:
        """Empreinte de ce que le menu doit montrer, hors éléments qui bougent tout seuls.

        Les durées « depuis X » en sont exclues : elles changent de minute en minute et
        provoqueraient une reconstruction, donc une perte du survol, pour rien.
        """
        return (
            self.snapshot.error,
            self.snapshot.identity,
            tuple(sorted((source, t["kind"], t.get("status")) for source, t in self.health.items())),
            tuple((item.id, item.fingerprint, item.weight, item.tag) for item in self.visible()),
        )

    @objc.python_method
    def build_menu(self, menu) -> None:
        self.shown = self.contents()
        # Plus aucune coche dans la colonne de gauche du menu principal : elle ne laisserait
        # qu'une gouttière vide devant les icônes. Le sous-menu des identités garde la sienne.
        menu.setShowsStateColumn_(False)
        menu.removeAllItems()
        self.rows = {}
        items = self.visible()
        if self.snapshot.impersonating:
            person = self.person_for(self.snapshot.identity)
            banner = self.add_action(menu, "", "viewAsSelf:")
            banner.setAttributedTitle_(
                _rich(f"Vu en tant que {person.label}", "cliquer pour revenir à ton profil", True)
            )
            banner.setImage_(_face(self.avatars, person.avatar, "person.crop.circle"))
            menu.addItem_(NSMenuItem.separatorItem())
        self.add_health(menu)
        # Bannière d'erreur seulement si la section des sources ne l'a pas déjà dit.
        if self.snapshot.error and not self.health:
            self.add_info(menu, "⚠︎ " + truncate(self.snapshot.error, 100))
        if not items and not self.snapshot.error:
            done = bool(self.snapshot.fetched_at)
            self.add_info(
                menu,
                "Rien à faire" if done else "Chargement…",
                "checkmark.circle" if done else "hourglass",
            )
        for kind in ORDER:
            self.add_group(menu, kind, [i for i in items if i.kind == kind])
        if menu.numberOfItems():
            menu.addItem_(NSMenuItem.separatorItem())
        self.add_footer(menu, summarize(items)[0])
        self.add_shortcuts(menu)

    @objc.python_method
    def add_shortcuts(self, menu) -> None:
        """Barre d'accès rapide, épinglée en tête : les lignes du pied, en icônes et en abrégé.

        Mêmes icônes, même ordre, même vocabulaire : ce sont les lignes du bas, réduites à ce
        qui tient sur une ligne. Chacune a la place de son libellé, et celle qu'un libellé court
        laisse libre va aux autres ; un libellé trop long est coupé net à la part suivante.

        Posée en dernier, mais insérée en premier : c'est le seul moment où le menu connaît sa
        largeur, celle de sa ligne la plus large.
        """
        entries = []
        for item, symbol in self.footer_rows:
            action = item.action()
            entries.append(
                (
                    symbol,
                    (str(item.attributedTitle().string()) if item.attributedTitle() else str(item.title())),
                    ("popViewAs:" if item.hasSubmenu() else str(action) if action else None)
                    if item.isEnabled()
                    else None,
                    getattr(NSColor, IDENTITY_TINT)() if item in self.footer_active else None,
                    item in self.footer_active,
                    str(item.toolTip() or "") or (str(item.title()) or "action"),
                )
            )
        if not entries:
            return
        width = max(menu.size().width, SHORTCUT_MIN * len(entries))
        row = shortcuts.Shortcuts.alloc().initWithFrame_(NSMakeRect(0, 0, width, shortcuts.ROW_HEIGHT))
        row.load(entries)
        row.on_pick = self.run_shortcut
        holder = NSMenuItem.alloc().init()
        holder.setView_(row)
        menu.insertItem_atIndex_(holder, 0)
        menu.insertItem_atIndex_(NSMenuItem.separatorItem(), 1)
        self.shortcut_row = row

    def popViewAs_(self, sender):
        """Rouvre la liste des identités là où le pointeur se trouve."""
        self.view_as_menu().popUpMenuPositioningItem_atLocation_inView_(None, NSEvent.mouseLocation(), None)

    @objc.python_method
    def run_shortcut(self, action: str) -> None:
        """Referme le menu, puis fait ce que la ligne du bas aurait fait.

        L'action est différée d'un tour de boucle. Agir dans la foulée du clic reviendrait à
        ouvrir une fenêtre depuis la boucle modale du menu, qui n'a pas fini de se dérouler :
        l'app se figeait, menu ouvert et clic sans effet. Le report la laisse se terminer.
        """
        menu = self.status_item.menu() if self.status_item is not None else None
        if menu is not None:
            menu.cancelTracking()
        self.performSelector_withObject_afterDelay_("runDeferred:", action, 0.0)

    def runDeferred_(self, action):
        handler = getattr(self, str(action).replace(":", "_"), None)
        if handler is not None:
            handler(self)

    @objc.python_method
    def add_health(self, menu) -> None:
        """Sources dégradées : laquelle ne répond pas, depuis quand, et ce que ça fausse.

        En tête du menu, parce que tout ce qui suit doit être lu en sachant qu'il est partiel.
        """
        # Une seule vue du dictionnaire pour toute la section : le fil de fond peut le vider
        # entre le test et le calcul du niveau, et `LEVELS[""]` lèverait en plein dessin.
        health = self.health
        if not health:
            return
        level = self.level(health)
        title, _ = LEVELS[level]
        # Le triangle des lignes est centré dans la même boîte que les avatars ; celui du titre
        # de section reste à la taille du chrome, comme tous les autres titres.
        badge = _row_image(_alert_symbol(level, ALERT_SIZE))
        header = NSMenuItem.alloc().init()
        header.setAttributedTitle_(_header(f"{title} ({len(health)})", LEVELS[level][1]))
        header.setImage_(_chrome_symbol("exclamationmark.triangle.fill", LEVELS[level][1]))
        header.setEnabled_(False)
        menu.addItem_(header)
        # Ce que GitHub annonce de son côté : la seule façon de savoir si la panne est chez eux.
        if self.service[1]:
            official = self.row_item(
                _rich(f"GitHub annonce : {self.service[1]}", "état officiel de ses services"),
                "openStatus:",
                "service",
                _row_image(_boxed_symbol("bolt.horizontal.circle")),
            )
            menu.addItem_(official)
        for source, trouble in sorted(health.items()):
            label, effet = SOURCES.get(source, (source, ""))
            kind = trouble["kind"]
            code = f"HTTP {trouble['status']}" if trouble.get("status") else CODES.get(kind, kind)
            # Un token qui manque se répare ici, pas sur la page d'état de GitHub : la ligne
            # porte alors le remède en clair et ouvre les réglages.
            manque = kind == "réglage"
            row = self.row_item(
                _rich(
                    f"{label} : {code}",
                    segments(("text", trouble["message"] if manque else effet), ("delay", since(trouble["since"]))),
                    tint=LEVELS[level][1],
                ),
                "openHelp:" if manque else "openStatus:",
                source,
                badge,
            )
            row.setToolTip_(trouble["message"])
            menu.addItem_(row)
        menu.addItem_(NSMenuItem.separatorItem())

    @objc.python_method
    def window_of(self, kind) -> str:
        """Fenêtre de temps d'une section, lue dans les réglages à chaque affichage.

        Le libellé suit donc le paramétrage : changer la profondeur du suivi change le titre,
        sans qu'aucune constante ne soit à mettre à jour ailleurs. La durée s'écrit avec la
        même fonction que les délais des lignes, pour que l'app ne parle qu'une seule langue.
        """
        fenetres = {Kind.RECENTLY_CLOSED: self.cfg.closed_days * 86400}
        secondes = fenetres.get(kind, 0)
        return spell(secondes) if secondes else ""

    @objc.python_method
    def add_group(self, menu, kind, items: list[Item]) -> None:
        if not items:
            return
        group = GROUPS[kind]
        if menu.numberOfItems():
            menu.addItem_(NSMenuItem.separatorItem())
        # L'ordre de la section ne bouge pas : c'est sa chronologie qui la rend lisible. Une
        # section actionnable n'est pas écrêtée : chacune de ses lignes compte dans le badge, et
        # un compte sans ligne à cliquer ne pourrait plus s'éteindre. Une section informative,
        # elle, est bornée pour de bon — mais si l'une de ses lignes compte quand même, elle est
        # rattrapée en fin de section, après la ligne d'écrêtage, plutôt que d'être escamotée.
        if group.is_action:
            montrees, rattrapees, cachees = items, [], []
        else:
            rows = self.cfg.closed_history_rows if kind is Kind.RECENTLY_CLOSED else MAX_ROWS_PER_GROUP
            plafond = max(1, rows)
            montrees, restant = items[:plafond], items[plafond:]
            rattrapees = [item for item in restant if item.weight]
            cachees = [item for item in restant if not item.weight]
        affichees = montrees + rattrapees
        # Le compte porte sur ce qui est affiché, et un « + » dit qu'il en reste derrière : un
        # nombre à son plafond ne le dit pas de lui-même. Les sections actionnables comptent
        # leurs notifications, pas leurs lignes, parce que c'est ce total qui monte jusqu'au badge.
        total = sum(item.weight for item in affichees) if group.is_action else len(affichees)
        header = NSMenuItem.alloc().init()
        # La fenêtre reste en minuscules : seul le libellé est capitalisé, une unité criée se
        # lit mal.
        fenetre = self.window_of(kind)
        titre = group.label.upper() + (f" · {fenetre}" if fenetre else "")
        header.setAttributedTitle_(_header(f"{titre} ({_capped(total, bool(cachees))})"))
        header.setImage_(_chrome_symbol(group.symbol, IDENTITY_TINT))
        header.setEnabled_(False)
        menu.addItem_(header)
        for item in montrees:
            self.add_row(menu, item)
        if cachees:
            self.add_info(menu, f"{len(cachees)} de plus, non affichés", "ellipsis")
        # Les rattrapées ferment la section : hors de la chronologie, mais devant les yeux.
        for item in rattrapees:
            self.add_row(menu, item)

    @objc.python_method
    def add_row(self, menu, item: Item) -> None:
        self.rows[item.id] = item
        count = str(item.weight) if item.weight else ""
        people = item.faces or (item.avatar,)
        tint = SECOND_TINT if item.closed else "systemRedColor"
        face = _face(self.avatars, people, item.group.symbol, count, tint=tint)
        # Les variantes ⌥ et ⌘ ne portent pas le compte : ce n'est pas ce qu'elles font.
        plain = _face(self.avatars, people, item.group.symbol) if count else face
        row = self.row_item(
            _rich(
                item.title,
                item.detail,
                self.state.is_new(item),
                item.chips,
                item.route,
                item.tag,
                tint if count else None,
                item.guarded,
            ),
            "openItem:",
            item.id,
            face,
        )
        row.setToolTip_(item.hint or item.title)
        menu.addItem_(row)
        menu.addItem_(
            self.row_item(
                _rich("Masquer : " + item.title, "jusqu'à la prochaine activité"),
                "dismissItem:",
                item.id,
                plain,
                NSEventModifierFlagOption,
            )
        )
        menu.addItem_(
            self.row_item(
                _rich("Copier le lien : " + item.title, item.url),
                "copyItem:",
                item.id,
                plain,
                NSEventModifierFlagCommand,
            )
        )

    @objc.python_method
    def row_item(self, title, selector: str, key: str, image=None, modifier: int | None = None):
        entry = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("", selector, "")
        entry.setAttributedTitle_(title)
        entry.setTarget_(self)
        entry.setRepresentedObject_(key)
        if image is not None:
            entry.setImage_(image)
        if modifier is not None:
            entry.setKeyEquivalentModifierMask_(modifier)
            entry.setAlternate_(True)
        return entry

    @objc.python_method
    def add_info(self, menu, text: str, symbol: str = ""):
        info = NSMenuItem.alloc().init()
        info.setAttributedTitle_(_note(text))
        if symbol:
            info.setImage_(_chrome_symbol(symbol))
        info.setEnabled_(False)
        menu.addItem_(info)
        return info

    @objc.python_method
    def add_action(self, menu, label: str, selector: str, key: str = "", symbol: str = ""):
        entry = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(label, selector, key)
        entry.setTarget_(self)
        if symbol:
            entry.setImage_(_chrome_symbol(symbol))
        menu.addItem_(entry)
        return entry

    @objc.python_method
    def footer_text(self, action_count: int) -> str:
        if self.fetching:
            state = "actualisation…"
        elif self.snapshot.fetched_at is None:
            state = "en attente"
        else:
            left = self.countdown()
            state = f"prochaine dans {countdown(left)}" if left > 0 else "actualisation imminente"
        quota = f"quota {self.snapshot.rate_remaining}" if self.snapshot.rate_remaining is not None else ""
        slowed = "rythme réduit, quota bas" if self.interval() > max(5, self.cfg.refresh_seconds) else ""
        frozen = f"⚠︎ figé depuis {countdown(int(self.frozen_for()))}" if self.is_frozen() else ""
        return " · ".join(p for p in (state, f"{action_count} notification(s)", quota, slowed, frozen) if p)

    @objc.python_method
    def refresh_title(self, action_count: int):
        """« Actualiser », suivi de son état en gris sur la même ligne.

        Deux lignes pour une seule information n'avaient pas de sens : le bouton et ce qu'il va
        faire tiennent ensemble, l'état gardant sa taille et sa couleur discrètes.
        """
        title = NSMutableAttributedString.alloc().init()
        title.appendAttributedString_(_run("Actualiser", 13.0))
        title.appendAttributedString_(
            _run("   " + self.footer_text(action_count), META_FONT, color=NSColor.secondaryLabelColor())
        )
        return title

    @objc.python_method
    def update_footer(self) -> None:
        """Rafraîchit le décompte sans reconstruire le menu ouvert."""
        if self.footer_item is not None:
            self.footer_item.setAttributedTitle_(self.refresh_title(summarize(self.visible())[0]))

    @objc.python_method
    def add_footer(self, menu, action_count: int) -> None:
        for note in self.snapshot.truncated:
            self.add_info(menu, f"limite atteinte : {note}", "exclamationmark.triangle")
        if self.snapshot.impersonating:
            self.add_info(menu, "mentions indisponibles à la place d'un collègue", "exclamationmark.triangle")
        # Les lignes du pied sont retenues dans l'ordre : la barre d'accès rapide les reprend
        # telles quelles, mêmes icônes, mêmes mots, même suite.
        self.footer_rows, self.footer_active = [], []
        self.footer_item = self.add_action(menu, "", "refresh:", "r", "arrow.clockwise")
        self.footer_item.setAttributedTitle_(self.refresh_title(action_count))
        self.footer_item.setToolTip_("Actualiser maintenant (⌘R)")
        self.footer_rows.append((self.footer_item, "arrow.clockwise"))
        hidden = len(self.state.dismissed_here())
        if hidden:
            row = self.add_action(
                menu, f"Réafficher {hidden} élément(s) masqué(s)", "restore:", symbol="arrow.uturn.backward"
            )
            row.setToolTip_(f"Réafficher les {hidden} élément(s) masqué(s)")
            self.footer_rows.append((row, "arrow.uturn.backward"))
        menu.addItem_(NSMenuItem.separatorItem())
        self.footer_rows.append((self.add_view_as(menu), "eye"))
        if self.bundle_program():
            # Coche en fin de libellé : la colonne de gauche porte déjà l'icône de la ligne.
            started = launchagent.is_enabled()
            row = self.add_action(
                menu, "Lancer au démarrage" + ("  ✓" if started else ""), "toggleLogin:", symbol="power"
            )
            row.setToolTip_(
                "Lancer au démarrage : activé, cliquer pour désactiver" if started
                else "Lancer au démarrage : désactivé, cliquer pour activer"
            )
            self.footer_rows.append((row, "power"))
            if started:
                self.footer_active.append(row)
        row = self.add_action(menu, "Sons" + ("  ✓" if self.cfg.sounds else ""), "toggleSounds:", symbol="bell")
        row.setToolTip_(
            "Sons : activés, cliquer pour couper" if self.cfg.sounds else "Sons : coupés, cliquer pour les activer"
        )
        self.footer_rows.append((row, "bell"))
        if self.cfg.sounds:
            self.footer_active.append(row)
        # Virgule pour les réglages, comme partout sur macOS. Les raccourcis clavier restent
        # les seules commandes atteignables quand le menu est déroulé au-delà de l'écran.
        row = self.add_action(menu, "Réglages et mode d'emploi", "openHelp:", ",", symbol="gearshape")
        row.setToolTip_("Réglages et mode d'emploi (⌘,)")
        self.footer_rows.append((row, "gearshape"))
        row = self.add_action(menu, "Quitter GitTodo", "quitApp:", "q", "xmark.circle")
        row.setToolTip_("Quitter GitTodo (⌘Q)")
        self.footer_rows.append((row, "xmark.circle"))

    @objc.python_method
    def view_as_menu(self):
        """Le sous-menu des identités, monté à part : la barre rapide le rouvre tel quel."""
        submenu = NSMenu.alloc().init()
        mine = self.add_action(submenu, f"Moi (@{self.snapshot.viewer or '…'})", "viewAsSelf:")
        mine.setState_(0 if self.snapshot.impersonating else 1)
        mine.setImage_(_face(self.avatars, self.person_for(self.snapshot.viewer).avatar, "person.crop.circle"))
        others = [p for p in self.snapshot.people if p.login != self.snapshot.viewer]
        submenu.addItem_(NSMenuItem.separatorItem())
        manquants = self.client.people_total - len(self.snapshot.people)
        if manquants > 0:
            # Même règle que partout ailleurs dans l'app : un compte écrêté le dit.
            self.add_info(
                submenu,
                f"{manquants} membre(s) de plus dans l'organisation, non lus",
                "ellipsis",
            )
        if not others:
            # Un sous-menu qui ne propose personne passe pour cassé : il dit plutôt d'où vient
            # l'annuaire, puisque c'est un réglage qui manque et pas une panne.
            self.add_info(
                submenu,
                "personne d'autre à proposer — ajoute « org:ton-organisation » au périmètre",
                "person.crop.circle.badge.questionmark",
            )
        # Les gens classés par action la plus récente sur les dépôts ; les inactifs après
        # un séparateur, pour qu'ils ne noient pas ceux avec qui tu travailles en ce moment.
        quiet = True
        for person in others:
            if quiet and person.last_seen is None and any(p.last_seen for p in others):
                submenu.addItem_(NSMenuItem.separatorItem())
                quiet = False
            suffix = f"  —  {ago(person.last_seen)}" if person.last_seen else ""
            entry = self.add_action(submenu, person.label + suffix, "viewAs:")
            entry.setRepresentedObject_(person.login)
            entry.setState_(1 if person.login == self.snapshot.identity else 0)
            entry.setImage_(_face(self.avatars, person.avatar, "person.crop.circle"))
        return submenu

    @objc.python_method
    def add_view_as(self, menu):
        """Sous-menu de bascule d'identité : lecture seule, avec le token courant."""
        parent = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Voir en tant que", None, "")
        parent.setImage_(_chrome_symbol("eye"))
        parent.setSubmenu_(self.view_as_menu())
        parent.setToolTip_("Voir les notifications et les PR d'un collègue")
        menu.addItem_(parent)
        return parent

    @objc.python_method
    def bundle_program(self) -> str | None:
        """Chemin de l'exécutable seulement si on tourne bien depuis GitTodo.app."""
        bundle = NSBundle.mainBundle()
        if str(bundle.bundleIdentifier() or "") != BUNDLE_ID:
            return None
        return str(bundle.executablePath() or "") or None

    # --- actions -------------------------------------------------------

    @objc.python_method
    def row_of(self, sender) -> Item | None:
        return self.rows.get(str(sender.representedObject() or ""))

    def openItem_(self, sender):
        if item := self.row_of(sender):
            NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(item.url))
            self.state.mark_seen([item])
            # L'histoire et les fils résolus se comptent jusqu'au clic, et pas jusqu'à un coup
            # d'oeil au menu : c'est l'ouverture qui vaut lecture.
            if item.kind is Kind.RECENTLY_CLOSED:
                self.state.mark_opened([item])
            elif item.read_on_open:
                self.state.mark_read(item)
            self.render()

    def dismissItem_(self, sender):
        if item := self.row_of(sender):
            self.state.dismiss(item)
            self.render()

    def copyItem_(self, sender):
        if item := self.row_of(sender):
            board = NSPasteboard.generalPasteboard()
            board.clearContents()
            board.setString_forType_(item.url, NSPasteboardTypeString)

    def viewAs_(self, sender):
        login = str(sender.representedObject() or "")
        self.set_identity(login if login and login != self.snapshot.viewer else None)

    def viewAsSelf_(self, sender):
        self.set_identity(None)

    def refresh_(self, sender):
        # Actualisation manuelle : on veut l'état réel, pas l'avis de la sonde — elle est
        # aveugle aux réactions et aux fils résolus. Toutes les sources à cadence lente sont
        # donc réarmées, sans quoi le bouton ne servirait à rien là où on appuie dessus : on
        # appuie juste après avoir répondu à un message, résolu un fil, poussé ou supprimé une
        # branche. Les clôturées surtout, qui se lisent toutes les cinq minutes et portent
        # précisément ces réponses.
        self.signature = ""
        self.notifications_at = None
        self.branches_at = None
        self.closures_at = None
        self.maybe_refresh_branches()
        self.start_fetch(spinner=True)

    def restore_(self, sender):
        self.state.restore_all()
        self.render()

    def openStatus_(self, sender):
        """L'état des services GitHub : la seule page qui dit si la panne est chez eux."""
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_("https://www.githubstatus.com"))

    def toggleSounds_(self, sender):
        self.reload_config()
        self.cfg.sounds = not self.cfg.sounds
        self.cfg.save()
        self.cfg_mtime = self.config_mtime()
        if self.menu_open:
            self.build_menu(self.menu)

    def toggleLogin_(self, sender):
        program = self.bundle_program()
        if not program:
            return
        if launchagent.is_enabled():
            launchagent.disable()
        else:
            launchagent.enable(program)

    @objc.python_method
    def apply_token(self, token: str) -> tuple[bool, str]:
        """Range un token neuf dans le trousseau, l'éprouve, et relance la lecture.

        Enregistrer sans essayer laisserait devant une app muette, sans savoir si le silence
        vient du token ou de GitHub : c'est l'aller-retour immédiat qui tranche, et il nomme le
        compte auquel le token donne accès.
        """
        trouble = store_token(token)
        if trouble:
            return False, f"token non enregistré : {trouble}"
        self.client.token(refresh=True)
        try:
            who = self.client.graphql("query { viewer { login } }", {})
        except GitHubError as exc:
            return False, f"token refusé par GitHub : {exc}"
        login = ((who or {}).get("viewer") or {}).get("login") or ""
        if not login:
            return False, "token enregistré, mais GitHub ne dit pas à qui il appartient"
        # Le token a changé : tout ce qui vient de l'ancien est à relire, sonde comprise.
        self.signature = ""
        self.branches_at = self.notifications_at = self.closures_at = None
        self.clear_incident("pull_requests")
        self.start_fetch(spinner=True)
        return True, f"token accepté pour @{login}, dans le trousseau « {KEYCHAIN_SERVICE} »"

    def openHelp_(self, sender):
        """Réglages modifiables et mode d'emploi, avec les valeurs réelles de l'installation."""
        self.help_window = manual.panel(
            {
                "identity": self.snapshot.identity or self.snapshot.viewer,
                "viewer": self.snapshot.viewer,
                "scope": self.cfg.scope,
                "token": self.client.token_origin,
                "apply_token": self.apply_token,
            }
        )
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.help_window.window.makeKeyAndOrderFront_(None)

    def quitApp_(self, sender):
        NSApplication.sharedApplication().terminate_(self)


def run() -> None:
    if not acquire_single_instance():
        print("GitTodo tourne déjà (une seule icône à la fois).", file=sys.stderr)
        return
    application = NSApplication.sharedApplication()
    delegate = GitTodoApp.alloc().init()
    application.setDelegate_(delegate)
    AppHelper.runEventLoop(installInterrupt=True)
