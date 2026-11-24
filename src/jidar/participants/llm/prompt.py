"""Construction des prompts, forme A (conception 7.3) : le gabarit de chat du
modèle est découvert par le service, et le prompt est assemblé en tokens,
morceau par morceau.

L'en-tête (gabarit, consignes, profil) est tokenisé d'un bloc ; le reste —
transcript, pensées, balises, pré-remplissage — mot par mot (le service garde
un cache), puis les listes sont mises bout à bout : le début du prompt est
stable par construction, et seuls les mots nouveaux sont tokenisés.

Règle : les tokens assemblés sont ceux que le tokeniseur donnerait pour le
texte entier. Un mot porte les espaces qui le précèdent, et les sauts de ligne
qui l'entourent selon le tokeniseur (`saut_de_ligne` de la fiche) : au début
du mot qui suit (`debut`) ou à la fin du mot qui précède (`fin`, Muse Glimmer,
dont le tokeniseur soude un saut de ligne à la ponctuation qui le précède).
Les pensées sont retokenisées d'après leur texte, comme le reste. En `fin`, le
dernier mot d'un événement change quand une ligne le suit : un token de plus
à recalculer par ligne nouvelle.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from jidar.inference import ChatSkeleton, InferenceService
from jidar.transcript import (
    Event,
    EventType,
    Marker,
    TextFormat,
    TranscriptCore,
    display_name,
    event_prefix,
    render_annotation,
    render_event,
    render_silence,
)

from .stream import Stream

#: Un mot avec les espaces et sauts de ligne qui le précèdent, ou ceux de la
#: fin du texte (`saut_de_ligne = "debut"`). Les espaces insécables ne séparent
#: pas les mots (spec I.4).
_WORD = re.compile(r"[ \n]*[^ \n]+|[ \n]+")
#: Un mot avec les espaces qui le précèdent et les sauts de ligne qui le
#: suivent, ou des blancs seuls — des espaces suivies de sauts de ligne vont
#: ensemble, comme chez Muse Glimmer (« \n») (`saut_de_ligne = "fin"`).
_WORD_END = re.compile(r" *[^ \n]+\n*| *\n+| +")
#: Taille au-delà de laquelle le cache des textes de pensée est vidé.
_THOUGHT_CACHE = 4096
#: Les valeurs du réglage `saut_de_ligne` (conception 7.3).
NEWLINE_MODES = ("debut", "fin")

#: Les unités du pré-remplissage : une balise entière, ou un mot.
_UNIT = re.compile(r"\[[^\]]*\]|[^ \n]+")
#: L'en-tête d'une ligne du transcript.
_HEADER = re.compile(r"\[[^\]]*\]")

TRANSCRIPT_INTRO = "\n\nTranscript de la partie, jusqu'à l'instant présent :\n\n"
#: Forme `question` : le transcript entre balises, la fin marquant l'instant
#: présent ; la balise ouvrante ne prétend pas que c'est le début de la partie.
QUESTION_INTRO = "\n\n<transcript>\n"
TRANSCRIPT_CLOSE = "\n</transcript>\n\n"
#: Les formes de la question `<agir>` (conception 7.3).
FORMS = ("liste_etat", "question")
THOUGHT_HEADER = "[{name} - pensée]"
#: La place de la réponse dans le transcript, pour une génération.
SPEECH_MARK = "<ta parole>"
THOUGHT_MARK = "<ta pensée>"
AGIR_REMINDER = "Réponds par un seul chiffre."

#: Un morceau de prompt : du texte, tokenisé mot par mot à l'assemblage.
Piece = str


@dataclass
class Thought:
    """Une pensée du participant (spec III.4), ancrée dans un silence de sa
    copie : elle commence à la frontière `start` de l'événement ; `ticks` : ses
    tokens tels que générés, un par tick, sauf ceux qui forment ensemble un
    même caractère, qui ne font qu'un tick. `closed` quand elle est finie
    (arrêtée, fin de tour du modèle, saut de ligne) : le token du saut de ligne
    compte, son texte s'arrête au saut de ligne (`thought_text`), et c'est ce
    texte que les prompts retokenisent (règle de tokenisation). `stream` : le
    flux de génération en cours (participant, `stream.py`), à jeter quand le
    contexte change."""

    event_index: int
    start: int
    ticks: list[tuple[int, ...]] = field(default_factory=list)
    closed: bool = False
    stream: Stream | None = field(default=None, compare=False, repr=False)

    @classmethod
    def of(cls, event_index: int, start: int, tokens: Sequence[int],
           closed: bool = False) -> "Thought":
        """Une pensée d'un token par tick (tests, diagnostics)."""
        return cls(event_index, start, [(t,) for t in tokens], closed)

    @property
    def tokens(self) -> list[int]:
        """Ses tokens, bout à bout."""
        return [t for tick in self.ticks for t in tick]

    @property
    def stop(self) -> int:
        """La frontière où s'arrêtent ses ticks."""
        return self.start + len(self.ticks)


class PromptBuilder:
    """Assemble les prompts d'un participant en tokens (conception 7.3)."""

    def __init__(
        self,
        service: InferenceService,
        skeleton: ChatSkeleton,
        system_text: str,
        profile_text: str,
        participant_id: str,
        name: str,
        fmt: TextFormat = TextFormat(),
        prefill_units: int = 12,
        form: str = "liste_etat",
        table: str = "",
        newline: str = "debut",
    ):
        """`name` : le nom du participant tel qu'au transcript (`display_name`).
        `form` : `liste_etat` (balise `<agir>`, état entre parenthèses) ou
        `question` (transcript entre balises, instant présent, puis « Que fait
        … à cet instant précis ? »). `table` : la ligne qui dit qui est autour
        de la table (`table_line`), après le profil. `newline` : où vont les
        sauts de ligne en tokenisant mot par mot (`NEWLINE_MODES`)."""
        if form not in FORMS:
            raise ValueError(f"forme de question inconnue : {form}")
        if newline not in NEWLINE_MODES:
            raise ValueError(f"saut de ligne : {newline!r}, attendu parmi {NEWLINE_MODES}")
        self._form = form
        self._newline_ends = newline == "fin"
        self._word = _WORD_END if self._newline_ends else _WORD
        self._service = service
        self._me = participant_id
        self._name = name
        self._fmt = fmt
        self._prefill_units = prefill_units
        # l'en-tête et l'ouverture de la réponse ne changent pas pendant la
        # partie : tokenisés d'un bloc, ils suivent la règle sans rien coûter
        # (chez Muse Glimmer, le point final des consignes et le saut de ligne du
        # gabarit forment un seul token). Les sauts de ligne de leurs bords vont
        # au texte voisin, selon le réglage : en `debut`, ceux qui les finissent
        # commencent le mot qui suit ; en `fin`, ceux qui commencent l'ouverture
        # finissent le mot qui précède.
        self._head_text = (
            skeleton.before_system
            + system_text
            + skeleton.system_to_user
            + profile_text
            + (f"\n\n{table}" if table else "")
            + (QUESTION_INTRO if form == "question" else TRANSCRIPT_INTRO)
        )
        reply = skeleton.user_to_assistant
        if self._newline_ends:
            self._head_trail = self._reply_trail = ""
            self._reply_lead = reply[: len(reply) - len(reply.lstrip("\n"))]
            reply = reply[len(self._reply_lead):]
            head = self._head_text
        else:
            self._reply_lead = ""
            head = self._head_text.rstrip("\n")
            self._head_trail = self._head_text[len(head):]
            self._reply_trail = reply[len(reply.rstrip("\n")):]
            reply = reply.rstrip("\n")
        self._head = service.tokenize(head)
        self._reply = service.tokenize(reply)
        # index d'événement -> (signature, tokens) : un événement inchangé n'est
        # ni rendu ni assemblé de nouveau ; le participant invalide les entrées
        # des événements que ses opérations touchent (`invalidate_from`)
        self._events: dict[int, tuple[tuple, list[int]]] = {}
        # index d'événement -> (signature, morceaux) : le rendu en texte, gardé
        # tant que l'événement ne change pas
        self._pieces: dict[int, tuple[tuple, list[Piece]]] = {}
        # tokens du début d'une pensée -> son texte (les pensées sont retokenisées)
        self._thought_texts: dict[tuple[int, ...], str] = {}
        # tokens d'un tick -> son texte
        self._tick_texts: dict[tuple[int, ...], str] = {}

    def invalidate_from(self, event_index: int) -> None:
        """Oublie les tokens gardés des événements à partir de cet index : une
        opération de copie les a modifiés (ou remplacés)."""
        for index in [i for i in self._events if i >= event_index]:
            del self._events[index]
        for index in [i for i in self._pieces if i >= event_index]:
            del self._pieces[index]

    # --- morceaux ---------------------------------------------------------

    def words(self, text: str) -> list[int]:
        """Les tokens d'un texte, mot par mot (les sauts de ligne selon le
        réglage)."""
        tokens: list[int] = []
        for word in self._word.findall(text):
            tokens += self._service.tokenize(word)
        return tokens

    def _assemble(self, pieces: Sequence[Piece]) -> list[int]:
        """Les tokens des morceaux mis bout à bout, découpés mot par mot comme
        un seul texte."""
        return self.words("".join(pieces))

    def _lead(self, text: str) -> tuple[str, str]:
        """En `fin`, les sauts de ligne qui commencent `text` — ils vont à la
        fin de ce qui précède — et le reste ; en `debut`, rien et `text`."""
        if not self._newline_ends:
            return "", text
        rest = text.lstrip("\n")
        return text[: len(text) - len(rest)], rest

    def _thought_raw(self, thought: Thought, count: int) -> str:
        """Le texte des `count` premiers ticks d'une pensée (`thought_text`) ;
        les ticks finissent sur des caractères entiers."""
        key = tuple(t for tick in thought.ticks[:count] for t in tick)
        if key not in self._thought_texts:
            if len(self._thought_texts) > _THOUGHT_CACHE:
                self._thought_texts.clear()
            self._thought_texts[key] = thought_text(self._service.detokenize(key)) if key else ""
        return self._thought_texts[key]

    def _thought_prefix(self, thought: Thought, count: int) -> str:
        """Le texte des `count` premiers ticks, sans espaces à la fin. Les
        portions d'une pensée sont des différences de ces débuts : des espaces
        vont au mot qui les suit, comme le tokeniseur les place — ce qui suit
        une pensée commence souvent par un blanc."""
        return self._thought_raw(thought, count).rstrip(" ")

    def _tick_text(self, tick: tuple[int, ...]) -> str:
        if tick not in self._tick_texts:
            self._tick_texts[tick] = self._service.detokenize(tick)
        return self._tick_texts[tick]

    def word_end(self, thought: Thought, count: int) -> int:
        """Le premier nombre de ticks, au moins `count`, où la pensée est entre
        deux mots, ou finie par son saut de ligne, ou au bout de ses ticks :
        une annotation ne s'insère pas au milieu d'un mot (spec III.4)."""
        ticks = thought.ticks
        for j in range(max(count, 0), len(ticks)):
            if j == 0 or self._thought_raw(thought, j).endswith((" ", "\n")):
                return j
            if "\n" in self._tick_text(ticks[j - 1]):  # la pensée finit là
                return j
            if self._tick_text(ticks[j]).startswith((" ", "\n")):
                return j
        return len(ticks)

    def unseen_from(
        self, replica: TranscriptCore, marker: Marker, thoughts: Sequence[Thought]
    ) -> int | None:
        """La frontière de la première annotation perçue que le penseur ne voit
        pas encore au marqueur — tombée dans le mot en cours de sa pensée
        (`_thought_pieces`) —, ou rien."""
        event = replica.event(marker.event_index)
        for thought in thoughts:
            if thought.event_index != marker.event_index or thought.start >= marker.boundary:
                continue
            upto = min(thought.stop, marker.boundary)
            for position, annotations in event.annotations.items():
                boundary = position + 1
                if not thought.start < boundary <= upto:
                    continue
                if not any(self._me in a.visibility for a in annotations):
                    continue
                if thought.start + self.word_end(thought, boundary - thought.start) > upto:
                    return boundary
        return None

    # --- transcript -------------------------------------------------------

    def transcript(
        self,
        replica: TranscriptCore,
        until: Marker | None = None,
        thoughts: Sequence[Thought] = (),
        causal: bool = False,
        follow: str = "",
    ) -> list[int]:
        """Les tokens du transcript du participant jusqu'au marqueur (tout, sans
        marqueur), ses pensées à leur place (spec III.4). `causal` : pour une
        décision au marqueur, les annotations de sa frontière en sont exclues
        — elles relèvent des actions de cette frontière (spec III.2, I.3).
        `follow` : les sauts de ligne qui commencent le texte d'après, que le
        réglage `fin` met à la fin du dernier événement (`_lead`). En `debut`,
        le transcript commence par les sauts de ligne qui finissent l'en-tête :
        il ne se lit qu'après lui."""
        count = len(replica) if until is None else until.event_index + 1
        shown: list[tuple[int, tuple, list[Piece]]] = []
        for index in range(count):
            event = replica.event(index)
            boundary = event.duration_ticks
            cut = until is not None and index == until.event_index
            if cut:
                boundary = until.boundary
            if event.type is EventType.SKIP or boundary == 0:
                continue
            own = [t for t in thoughts if t.event_index == index and t.start < boundary]
            drop = cut and causal
            signature = (
                boundary, event.duration_ticks, event.end, drop,
                tuple((t.start, tuple(t.ticks), t.closed) for t in own),
            )
            known = self._pieces.get(index)
            if known is None or known[0] != signature:
                known = (signature, self._event_pieces(replica, event, boundary, own, drop))
                self._pieces[index] = known
            if known[1]:
                shown.append((index, signature, known[1]))
        separator = self._fmt.event_separator
        tokens: list[int] = []
        for position, (index, signature, pieces) in enumerate(shown):
            # le séparateur de lignes commence l'événement qui suit (`debut`) ou
            # finit celui qui précède (`fin`)
            last = position == len(shown) - 1
            if self._newline_ends:
                lead, trail = "", follow if last else separator
            else:  # le premier porte les sauts de ligne qui finissent l'en-tête
                lead, trail = (self._head_trail if position == 0 else separator), ""
            key = (signature, lead, trail)
            cached = self._events.get(index)
            if cached is None or cached[0] != key:
                cached = (key, self._assemble([lead, *pieces, trail]))
                self._events[index] = cached
            tokens += cached[1]
        return tokens

    def _event_pieces(
        self,
        replica: TranscriptCore,
        event: Event,
        boundary: int,
        thoughts: Sequence[Thought],
        drop_last: bool = False,
    ) -> list[Piece]:
        """Les morceaux de l'événement jusqu'à la frontière ; `drop_last` : sans
        les annotations de cette frontière."""
        shown = event_prefix(event, boundary)
        if drop_last and boundary - 1 in shown.annotations:
            kept = {k: v for k, v in shown.annotations.items() if k < boundary - 1}
            shown = replace(shown, annotations=kept)
        if not thoughts:
            text = render_event(replica, shown, self._me, self._fmt)
            return [text] if text else []
        pieces: list[Piece] = []
        position = 0
        for thought in sorted(thoughts, key=lambda t: t.start):
            silence = self._silence(replica, shown, position, thought.start)
            if thought.start > position and silence:
                space = " " if position else ""
                pieces.append(space + silence)
            if pieces:  # une pensée commence une ligne (rien avant : déjà le cas)
                pieces.append(self._fmt.event_separator)
            upto = min(thought.stop, boundary)
            pieces += self._thought_pieces(replica, shown, thought, upto)
            position = upto if thought.closed else boundary
        silence = self._silence(replica, shown, position, boundary) if position < boundary else ""
        if silence:
            pieces.append(" " + silence)
        return pieces

    def _silence(self, replica: TranscriptCore, event: Event, start: int, stop: int) -> str:
        """Le rendu du silence entre deux frontières, avec ses annotations
        (vide pour une portion de 0 s)."""
        return render_silence(replica, event, self._me, self._fmt, start, stop)

    def _thought_pieces(
        self, replica: TranscriptCore, event: Event, thought: Thought, upto: int
    ) -> list[Piece]:
        """L'en-tête de la pensée puis son texte jusqu'à la frontière `upto`, les
        annotations perçues insérées à la fin du mot où elles tombent (spec
        III.4) : une annotation dont le mot n'est pas fini à `upto` n'est pas
        encore vue."""
        pieces: list[Piece] = [THOUGHT_HEADER.format(name=self._name)]
        places: dict[int, list[str]] = {}  # ticks de la pensée -> annotations
        for position, annotations in event.annotations.items():
            boundary = position + 1
            if not thought.start < boundary <= upto:
                continue
            visible = sorted(
                (a for a in annotations if self._me in a.visibility), key=lambda a: a.author
            )
            if not visible:
                continue
            place = self.word_end(thought, boundary - thought.start)
            if thought.start + place <= upto:
                places.setdefault(place, []).extend(
                    render_annotation(replica, a, self._fmt) for a in visible)
        done = ""  # le texte de la pensée déjà placé
        for place in sorted(places):
            pieces.append(self._thought_prefix(thought, place)[len(done):])
            done += pieces[-1]
            pieces.append(" " + " ".join(places[place]))
        pieces.append(self._thought_prefix(thought, upto - thought.start)[len(done):])
        return [piece for piece in pieces if piece]

    # --- prompts ----------------------------------------------------------

    def hands_at(
        self, replica: TranscriptCore, until: Marker | None = None, causal: bool = False
    ) -> frozenset[str]:
        """Qui a la main levée à l'instant présent (au marqueur) ; `causal` :
        sans les annotations de la frontière."""
        if until is None:
            return replica.state.hands_raised
        boundary = until.boundary - 1 if causal and until.boundary else until.boundary
        boundary = min(boundary, replica.event(until.event_index).duration_ticks)
        return replica.state_at(Marker(until.event_index, boundary)).hands_raised

    def raised_hands(
        self, replica: TranscriptCore, until: Marker | None = None, causal: bool = False
    ) -> str:
        """La ligne qui dit qui a la main levée à l'instant présent (au
        marqueur), vide si personne ; `causal` : sans les annotations de la
        frontière, comme le transcript d'une décision."""
        hands = self.hands_at(replica, until, causal)
        names = sorted(display_name(replica, p) for p in hands if p != self._me)
        if self._me in hands:
            names.append("toi")
        if not names:
            return ""
        if len(names) == 1:
            return f"Main levée : {names[0]}."
        return f"Mains levées : {', '.join(names[:-1])} et {names[-1]}."

    def agir(
        self,
        replica: TranscriptCore,
        marker: Marker,
        thoughts: Sequence[Thought],
        situation: str,
        labels: Sequence[str],
    ) -> list[int]:
        """La question d'action au marqueur : le transcript jusqu'à lui, sans
        les annotations de sa frontière (`causal`, spec III.2), puis la
        question, avec la ligne des mains levées s'il y en a. Forme
        `liste_etat` : la balise `<agir>` et l'état entre parenthèses ; forme
        `question` : la fin du transcript, l'instant présent dit en clair, puis
        la question. Le prompt construit son transcript lui-même : en `fin`, le
        saut de ligne qui commence la question y finit le dernier événement."""
        name = self._name
        # une main levée dans le mot en cours d'une pensée n'est pas encore vue
        unseen = self.unseen_from(replica, marker, thoughts)
        seen_until = marker if unseen is None else Marker(marker.event_index, unseen)
        hands = self.raised_hands(replica, seen_until, causal=True)
        lines = "\n".join(f"{n}. {text}" for n, text in enumerate(labels, start=1))
        if self._form == "question":
            present = situation[:1].upper() + situation[1:]
            tail = (f"{TRANSCRIPT_CLOSE}Instant présent : {present}.\n"
                    + (f"{hands}\n" if hands else "")
                    + f"\nQue fait {name} à cet instant précis ?\n{lines}\n{AGIR_REMINDER}")
        else:
            tail = f"\n<agir> {name}, à cet instant ({situation}) :\n{lines}\n{AGIR_REMINDER}"
            if hands:
                tail = f"\n{hands}" + tail
        transcript = self.transcript(
            replica, marker, thoughts, causal=True, follow=self._lead(tail)[0]
        )
        return self._prompt(transcript, tail)

    def speech(self, replica: TranscriptCore, thoughts: Sequence[Thought] = ()) -> list[int]:
        """Le prompt `<parler>` : tout le transcript, la locution en cours du
        participant (au moins son en-tête) suivie du marqueur `<ta parole>`, la
        balise, puis la réponse pré-remplie des derniers mots ou balises du
        transcript, à travers les lignes."""
        name = self._name
        last = replica.event(len(replica) - 1) if len(replica) else None
        opens = last is None or not _is_open_locution(last, self._me)
        line = self._fmt.locution.format(name=name) if opens else ""
        task = self._task_tail(SPEECH_MARK, self.raised_hands(replica), f"<parler> {name}")
        after = (self._fmt.event_separator + line if opens else "") + task
        tokens = self.transcript(replica, None, thoughts, follow=self._lead(after)[0])
        if not tokens:
            after = line + task
        groups = self._last_groups(replica, None, thoughts)
        if opens:
            groups.append([line])
        return self._prompt(tokens, after, self._quote(groups))

    def thinking(
        self, replica: TranscriptCore, thought: Thought, thoughts: Sequence[Thought]
    ) -> list[int]:
        """Le prompt `<penser>` : le transcript jusqu'où va la pensée en cours
        (elle comprise) suivi du marqueur `<ta pensée>`, la balise, puis la
        réponse pré-remplie des derniers mots ou balises du transcript."""
        name = self._name
        until = Marker(thought.event_index, thought.stop)
        pieces: list[Piece] = []
        if not thought.ticks:  # la pensée commence : son en-tête, sur sa ligne
            event = replica.event(thought.event_index)
            pieces = self._thought_pieces(replica, event, thought, thought.stop)
        task = self._task_tail(THOUGHT_MARK, self.raised_hands(replica, until),
                               f"<penser> {name}")
        line = "".join(pieces)
        after = (self._fmt.event_separator + line if pieces else "") + task
        tokens = self.transcript(replica, until, thoughts, follow=self._lead(after)[0])
        if not tokens:
            after = line + task
        groups = self._last_groups(replica, until, thoughts)
        if pieces:
            groups.append(pieces)
        return self._prompt(tokens, after, self._quote(groups))

    def _prompt(
        self, transcript: Sequence[int], after: str, prefill: Sequence[Piece] | None = None
    ) -> list[int]:
        """Le prompt entier : l'en-tête, le transcript (construit avec
        `follow` : les sauts de ligne qui commencent `after`), `after` — le
        texte jusqu'à la tâche —, l'ouverture de la réponse, puis le
        pré-remplissage (aucun pour une question d'action). Les sauts de ligne
        des jonctions vont où le réglage le dit."""
        lead, rest = self._lead(after)
        head = self._head
        if self._newline_ends:
            if not transcript and lead:  # rien entre l'en-tête et `after`
                head = self._service.tokenize(self._head_text + lead)
            text = rest + self._reply_lead
        else:
            text = after if transcript else self._head_trail + after
        end = self._reply_trail + "".join(prefill or ())
        return [*head, *transcript, *self.words(text), *self._reply, *self.words(end)]

    def _task_tail(self, mark: str, hands: str, task: str) -> str:
        """Après le transcript d'une génération : le marqueur de la réponse, la
        ligne des mains levées, la balise de la tâche (forme `question` : la
        balise fermante du transcript avant la ligne des mains)."""
        if self._form == "question":
            return f" {mark}{TRANSCRIPT_CLOSE}" + (f"{hands}\n\n" if hands else "") + task
        return f" {mark}\n" + (f"{hands}\n" if hands else "") + task

    # --- pré-remplissage --------------------------------------------------

    def _last_groups(
        self, replica: TranscriptCore, until: Marker | None, thoughts: Sequence[Thought]
    ) -> list[list[Piece]]:
        """Les morceaux des derniers événements rendus jusqu'au marqueur, un
        groupe par événement, assez pour le pré-remplissage. Sans les
        annotations (mains levées, demandes d'aparté, documents) : ces actions
        discrètes restent dans le transcript, mais la citation ne garde que les
        événements et les paroles, qu'elles hachaient."""
        groups: list[list[Piece]] = []
        budget = self._prefill_units
        count = len(replica) if until is None else until.event_index + 1
        for index in range(count - 1, -1, -1):
            event = replica.event(index)
            boundary = event.duration_ticks
            if until is not None and index == until.event_index:
                boundary = until.boundary
            if event.type is EventType.SKIP or boundary == 0:
                continue
            own = [t for t in thoughts if t.event_index == index and t.start < boundary]
            plain = replace(event, annotations={})
            pieces = self._event_pieces(replica, plain, boundary, own)
            if not pieces:
                continue
            groups.insert(0, pieces)
            budget -= sum(_units(piece) for piece in pieces)
            if budget <= 0:
                break
        return groups

    def _quote(self, groups: list[list[Piece]]) -> list[Piece]:
        """Les derniers mots ou balises des groupes (au plus `prefill_units`),
        retours à la ligne gardés. La citation finit à la fin du transcript et
        commence toujours au début d'une ligne : coupée au milieu d'une ligne,
        elle en garde l'en-tête
        (`[MJ Alice parle]`, `[Zorro - pensée]`) suivi de « … », pour que
        chaque fragment cité reste attribué."""
        pieces: list[Piece] = []
        for group in groups:
            if pieces:
                pieces.append(self._fmt.event_separator)
            pieces += group
        quoted: list[Piece] = []
        remaining = self._prefill_units
        cut: tuple[int, int] | None = None
        for index in range(len(pieces) - 1, -1, -1):
            piece = pieces[index]
            units = _units(piece)
            offset = 0
            if units > remaining:
                offset = [m.start() for m in _UNIT.finditer(piece)][-remaining]
                piece = piece[offset:]
                units = remaining
            quoted.insert(0, piece)
            remaining -= units
            if remaining <= 0:
                cut = (index, offset)
                break
        line = "" if cut is None else _line_before(pieces, *cut)
        while quoted and not quoted[0].strip():
            line += quoted.pop(0)
        if quoted:
            stripped = quoted[0].lstrip(" \n")
            line += quoted[0][: len(quoted[0]) - len(stripped)]
            quoted[0] = stripped
        if "\n" in line:
            return quoted
        header = _HEADER.match(line)
        if header is None or not quoted:
            return quoted
        if not line[header.end():].strip():
            return [header.group() + " ", *quoted]
        return [header.group() + " … ", *quoted]


def thought_text(text: str) -> str:
    """Le texte d'une pensée d'après ses tokens détokenisés : il s'arrête au
    saut de ligne qui la finit (spec III.4)."""
    return text.split("\n", 1)[0]


def table_line(replica: TranscriptCore, me: str) -> str:
    """Qui est autour de la table, dans l'ordre des participants, le
    participant animé marqué « (toi) » : sans cela, qui n'a pas encore parlé
    n'existe pour personne."""
    names = [
        display_name(replica, p.id) + (" (toi)" if p.id == me else "")
        for p in replica.participants.values()
    ]
    joined = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} et {names[-1]}"
    return f"Autour de la table : {joined}."


def _units(piece: Piece) -> int:
    """Les mots ou balises d'un morceau."""
    return len(_UNIT.findall(piece))


def _line_before(pieces: Sequence[Piece], index: int, offset: int) -> str:
    """Le texte de la ligne avant la coupure (`index`, `offset`)."""
    text = ""
    for position in range(index, -1, -1):
        piece = pieces[position]
        if position == index:
            piece = piece[:offset]
        newline = piece.rfind("\n")
        if newline >= 0:
            return piece[newline + 1 :] + text
        text = piece + text
    return text


def _is_open_locution(event: Event, me: str) -> bool:
    return event.type is EventType.LOCUTION and event.speaker == me and event.end is None
