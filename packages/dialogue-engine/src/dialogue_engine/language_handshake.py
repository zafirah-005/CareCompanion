"""CV-10: confirm the on-file preferred language by voice on the first call.

Reuses the exact mid-call-switch mechanism (``engine._switch_language``) rather
than a parallel "which language" slot: :class:`~dialogue_engine.state.DialogueState`
``.language`` is seeded from ``Patient.preferred_language`` before the call
starts, and this node just asks the patient to confirm or redirect it. Naming a
different language produces
:class:`~dialogue_engine.extraction.LanguageSwitchRequested` exactly as it
would mid-call — ``engine.advance`` handles it identically, re-presenting this
node in the new language. Confirming is a normal yes/no ``Extracted`` turn,
leaving a terminal ``SlotRecord`` as the audit trail that the language was
explicitly confirmed on this call.

Deliberately not a dedicated ``one_of(["mr", "hi", "en"])`` node: that would
create a second place "the current language" is recorded (a ``SlotRecord``
alongside ``DialogueState.language``) that could drift out of sync, with its
own re-ask/give-up handling. Reusing the switch mechanism keeps one source of
truth and one code path for every way language can change, whether that's on
turn one or turn thirty.

The keypad menu (``LANGUAGE_MENU``) sits alongside the spoken answer, not in
place of it: on a phone line a keypad press is exact where Marathi ASR over
8 kHz audio is not (architecture.md risk 1), and on the local-mic path there is
no keypad at all. A press goes through ``engine.advance_language_key``, which
sets ``DialogueState.language`` exactly as a spoken switch would.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from dialogue_engine.graph import Graph, NodeSpec, build_graph
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.validators import yes_no

LANGUAGE_HANDSHAKE_NODE_ID = "language_handshake"

_CONFIRM_PROMPT_KEY = "language_handshake.confirm"

#: CV-10's keypad menu, in the order it is announced. Data, not code: the
#: announced digit comes from here (the ``language_menu.option`` content item
#: declares it as a ``{digit}`` variable), so what the patient hears and what
#: a press does can't drift apart.
LANGUAGE_MENU: tuple[tuple[str, SupportedLanguage], ...] = (
    ("1", SupportedLanguage.HINDI),
    ("2", SupportedLanguage.MARATHI),
    ("3", SupportedLanguage.ENGLISH),
)
LANGUAGE_MENU_KEYS: Mapping[str, SupportedLanguage] = MappingProxyType(dict(LANGUAGE_MENU))

#: The content key each menu line is spoken from, once per language, each in
#: its own language.
LANGUAGE_MENU_OPTION_KEY = "language_menu.option"


def build_language_handshake(
    *, prompt_key: str = _CONFIRM_PROMPT_KEY, max_reasks: int = 2
) -> Graph:
    """A standalone one-node graph: confirm the language the call started in.
    Composed before the rest of a call's graph (e.g. check-in), not merged into
    it — the handshake's outcome is the call's language, not one of its slots.
    """
    return build_graph(
        [
            NodeSpec(
                id=LANGUAGE_HANDSHAKE_NODE_ID,
                slot=LANGUAGE_HANDSHAKE_NODE_ID,
                validator=yes_no(),
                prompt_key=prompt_key,
                max_reasks=max_reasks,
            )
        ],
        activated_components=frozenset(),
    )
