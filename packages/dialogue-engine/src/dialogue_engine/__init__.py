"""dialogue-engine — deterministic flow graph, slot store and re-ask policy.

A library, not a service (CLAUDE.md). No I/O, no clock, no randomness, and no
model beyond the injected :class:`~dialogue_engine.extraction.SlotExtractor` —
the graph alone decides what to ask next; the model only ever extracts a slot
value from what the patient said. See docs/phases.md 2.1 and the package
docstrings in ``graph.py``, ``state.py`` and ``engine.py`` for the design.
"""

from __future__ import annotations

from dialogue_engine.checkin import (
    CheckInKind,
    CheckInObservations,
    SymptomObservation,
    SymptomSpec,
    SymptomTrend,
    build_checkin,
    build_evening_checkin,
    build_morning_checkin,
    classify_trend,
    missed_checkin,
    observe_checkin,
    reported_symptom,
    severity_node_id,
)
from dialogue_engine.engine import (
    AdvanceResult,
    DialogueComplete,
    advance,
    advance_language_key,
    advance_no_input,
)
from dialogue_engine.extraction import (
    Extracted,
    ExtractionResult,
    FakeSlotExtractor,
    NotUnderstood,
    Refused,
    SlotExtractor,
)
from dialogue_engine.graph import Graph, GraphError, Node, NodeSpec, build_graph
from dialogue_engine.progress_summary import (
    ComponentSummary,
    DailySummaryInput,
    SummaryLine,
    build_end_of_day_summary,
)
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord, resume, start
from dialogue_engine.validators import (
    SlotValidator,
    SlotValue,
    ValidationFailed,
    ValidationOk,
    ValidationResult,
    integer_range,
    non_empty_text,
    numeric_range,
    one_of,
    yes_no,
)

__version__ = "0.1.0"

__all__ = [
    "AdvanceResult",
    "CaptureState",
    "CheckInKind",
    "CheckInObservations",
    "ComponentSummary",
    "DailySummaryInput",
    "DialogueComplete",
    "DialogueState",
    "Extracted",
    "ExtractionResult",
    "FakeSlotExtractor",
    "Graph",
    "GraphError",
    "Node",
    "NodeSpec",
    "NotUnderstood",
    "Refused",
    "SlotExtractor",
    "SlotRecord",
    "SlotValidator",
    "SlotValue",
    "SummaryLine",
    "SymptomObservation",
    "SymptomSpec",
    "SymptomTrend",
    "ValidationFailed",
    "ValidationOk",
    "ValidationResult",
    "__version__",
    "advance",
    "advance_language_key",
    "advance_no_input",
    "build_checkin",
    "build_end_of_day_summary",
    "build_evening_checkin",
    "build_graph",
    "build_morning_checkin",
    "classify_trend",
    "integer_range",
    "missed_checkin",
    "non_empty_text",
    "numeric_range",
    "observe_checkin",
    "one_of",
    "reported_symptom",
    "resume",
    "severity_node_id",
    "start",
    "yes_no",
]
