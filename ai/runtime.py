from __future__ import annotations

from copy import copy
from dataclasses import dataclass, field, replace

import numpy as np

from ai import dialogue
from ai.dialogue import audit
from ai.dialogue import confidence as calibration
from ai.dialogue import doubts, focus, memory
from ai.dialogue import opening as opening_model
from ai.dialogue import origin, ranking, replay, resume, review, selective
from ai.dialogue import subjects as subject_model
from ai.dialogue import switching as switch_model
from ai.dialogue import tracking, trajectory, transition
from ai.dialogue.audit.resolve import resolve as audit_request
from ai.dialogue.grounding import Grounder
from ai.dialogue.implicit.resolve import resolve as resolve_implicit
from ai.dialogue.opening.resolve import resolve as opening_request
from ai.dialogue.origin.resolve import resolve as resolve_origin
from ai.dialogue.planning import Planner
from ai.dialogue.planning.resolve import resolve as plan_request
from ai.dialogue.replay.resolve import resolve as replay_request
from ai.dialogue.review.resolve import recheck_date
from ai.dialogue.review.resolve import resolve as review_memory
from ai.dialogue.shorthand import Shorthand, compact_initials, subject_slots
from ai.dialogue.subjects.resolve import resolve as subject_request
from ai.dialogue.switching.resolve import preserve_question
from ai.dialogue.switching.resolve import resolve as switch_request
from ai.model import checkpoint, estimation, features, network, reliability, sequence, teacher_spans
from ai.model.catalog import Ranker as CatalogRanker
from ai.model.checkpoint import PROTOCOL
from ai.schema import CONTEXTS, INTENTS, QUESTIONS, TAGS, decode, tokenize


@dataclass(eq=False)
class Model:
    params: dict[str, np.ndarray]
    vocab: dict[str, int]
    conversation: dialogue.Dialogue | None = None
    recall: memory.Memory | None = None
    recovery: memory.Memory | None = None
    clarifier: doubts.Clarifier | None = None
    judge: calibration.Judge | None = None
    specialist: focus.Focus | None = None
    policy: trajectory.Trajectory | None = None
    tracker: tracking.Tracker | None = None
    ranker: ranking.Ranker | None = None
    transitions: transition.Transition | None = None
    selection: selective.Selective | None = None
    reviewer: review.Review | None = None
    locator: origin.Origin | None = None
    auditor: audit.Audit | None = None
    reviser: replay.Replay | None = None
    subjects: subject_model.Subjects | None = None
    catalog: CatalogRanker | None = None
    opening: opening_model.Opening | None = None
    switching: switch_model.Switching | None = None
    planner: Planner | None = None
    grounder: Grounder | None = None
    shorthand: Shorthand | None = None
    reader: Model | None = None
    resumer: opening_model.Opening | None = None
    calibration_weights: np.ndarray | None = None
    anchor: Model | None = None
    implicit: memory.Memory | None = None
    estimator: estimation.Estimator | None = None
    version: str = field(init=False)

    def __post_init__(self):
        if self.recall and not self.conversation:
            raise ValueError("memory requires a dialogue model")
        if self.recovery and not self.recall:
            raise ValueError("recovery requires a memory model")
        if self.clarifier and not self.recovery:
            raise ValueError("clarifier requires a recovery model")
        if self.judge and not self.clarifier:
            raise ValueError("confidence model requires a clarifier")
        if self.specialist and not self.judge:
            raise ValueError("focus model requires a calibrated dialogue model")
        if self.policy and not self.specialist:
            raise ValueError("trajectory model requires a focus model")
        if self.tracker and not self.policy:
            raise ValueError("tracking requires a dialogue policy")
        if self.ranker and not self.tracker:
            raise ValueError("ranking requires a dialogue tracker")
        if self.transitions and not self.ranker:
            raise ValueError("transitions require a dialogue ranker")
        if self.selection and not self.transitions:
            raise ValueError("selective memory requires transitions")
        if self.reviewer and not self.selection:
            raise ValueError("review requires selective memory")
        if self.locator and not self.reviewer:
            raise ValueError("origin tracking requires review")
        if self.auditor and not self.locator:
            raise ValueError("automatic checks require origin tracking")
        if self.reviser and not self.auditor:
            raise ValueError("dialogue replay requires an auditor")
        if self.subjects and not self.reviser:
            raise ValueError("subject recognition requires dialogue replay")
        if self.grounder and (not self.planner or not self.catalog):
            raise ValueError("schedule grounding requires a planner and a catalog ranker")
        if self.shorthand and not self.grounder:
            raise ValueError("shorthand requires schedule grounding")
        if self.estimator is not None and (not self.anchor or self.calibration_weights is not None):
            raise ValueError("estimator requires an anchor and raw scores")
        self.calibration_weights = reliability.validate(self.calibration_weights)
        self.version = checkpoint.signature(self)

    def with_components(self, **changes) -> Model:
        return replace(self, **changes)

    def save(self, path):
        checkpoint.save(self, path)

    @classmethod
    def load(cls, path) -> Model:
        return checkpoint.load(path, cls)

    def _read(self, text, context, history):
        if context not in CONTEXTS:
            raise ValueError("invalid context")
        tokens = tokenize(text)
        if self.shorthand and context == "free":
            tokens = compact_initials(tokens)
        primary = self._parse(tokens, context, history)
        if self.reader and context == "free" and dialogue.needs_support(tokens, history, primary):
            assistant = copy(self)
            assistant.params, assistant.vocab, assistant.reader = self.reader.params, self.reader.vocab, None
            alternative = assistant._parse(tokens, context, history)
            if dialogue.prefer_reader(tokens, history, primary, alternative):
                primary = alternative
        return primary, tokens

    def standalone(self, text, context, history=None):
        primary, tokens = self._read(text, context, history)
        if self.implicit:
            primary = teacher_spans.refine(primary, tokens)
        previous = primary
        if self.anchor:
            assistant = copy(self)
            assistant.params, assistant.vocab = self.anchor.params, self.anchor.vocab
            previous = assistant._parse(tokens, context, history)
            if self.implicit:
                previous = teacher_spans.refine(previous, tokens)
            primary = reliability.reconcile(primary, previous, tokens)
        return primary, previous, tokens

    def parse(self, text, context="free", history=None):
        if history and history.last:
            primary, tokens = self._read(text, context, history)
            if self.resumer and context == "free":
                primary = resume.resolve(primary, self.resumer, tokens, history)
            if self.implicit and context == "free":
                return resolve_implicit(primary, self.implicit, tokens, history)
            return primary
        primary, previous, tokens = self.standalone(text, context, history)
        if self.estimator is not None:
            return self.estimator.apply(primary, previous, tokens, self.vocab)
        if self.calibration_weights is not None:
            return reliability.apply(primary, self.calibration_weights)
        return primary

    def _parse(self, tokens, context, history):
        result = self._propose(tokens, context, history)
        if self.locator and context == "free":
            correction = resolve_origin(result, self.locator, tokens, history)
            if correction is not None:
                return correction
        if self.reviewer and context == "free":
            if result.get("conflict") == "ask_date":
                checked = recheck_date(result, tokens, history, self._propose)
                return plan_request(checked, self.planner, tokens, history) if self.planner else checked
            result = review_memory(result, self.reviewer, tokens, history)
        if self.auditor and context == "free":
            result = audit_request(result, self.auditor, tokens, history, self.tracker)
        if self.reviser and context == "free":
            result = replay_request(result, self.reviser, tokens, history)
        if self.subjects and context == "free":
            result = subject_request(result, self.subjects, tokens, history, self.tracker)
        if self.opening and context == "free":
            result = opening_request(result, self.opening, tokens, history)
        if self.switching and context == "free" and history and history.last:
            result = switch_request(result, self.switching, tokens, history, self.opening)
        if self.planner and context == "free":
            result = plan_request(result, self.planner, tokens, history)
        if self.shorthand and context == "free":
            result = subject_slots(result, tokens)
        if "slot_edges" in self.params and context == "free" and self.switching:
            result = preserve_question(
                result, tokens, history, lambda: self.interpret(tokens, context, None)[0]
            )
        return result

    def _propose(self, tokens, context, history):
        result, trace = self.interpret(tokens, context, history)
        if self.judge and trace:
            result = self.judge.resolve(result, tokens, history, trace)
            if self.specialist:
                focused = self.specialist.predict(tokens, history)
                result = focus.resolve(result, focused, tokens, history)
                if self.policy:
                    turn = self.policy.predict(tokens, history)
                    result = trajectory.resolve(result, turn, tokens, history, focused)
        if self.specialist:
            sequence.align_clauses(tokens, result["actions"])
        if self.tracker and context == "free":
            result = tracking.resolve(result, self.tracker, tokens, history)
            if self.ranker:
                result = ranking.resolve(result, self.ranker, tokens, history)
            if self.transitions:
                result = transition.resolve(result, self.transitions, tokens, history)
            if self.selection:
                result = selective.resolve(result, self.selection, tokens, history)
        return result

    def interpret(self, tokens, context, history):
        inputs = features.batch([features.encode(self.vocab, context, tokens)])
        predictions, _ = network.forward(self.params, inputs)
        action, slot = predictions[:2]
        if "transitions" in self.params:
            choices, tags, confidence = sequence.resolve(
                action[:, 0],
                slot[:, 0],
                self.params["transitions"],
                self.params["slot_support"],
                clause=predictions[3][0] if "track_clause" in self.params else None,
                slot_edges=self.params.get("slot_edges"),
            )
        else:
            choices = action[:, 0].argmax(axis=1)
            tags = slot[:, 0].argmax(axis=1)
            confidence = min(action.max(axis=-1).min(), slot.max(axis=-1).min())
        actions = decode(tokens, [INTENTS[i] for i in choices], [TAGS[i] for i in tags])
        result = {
            "schema": PROTOCOL,
            "version": self.version,
            "confidence": float(confidence),
            "actions": actions,
        }
        if (
            len(predictions) >= 3
            and len(actions) == 1
            and actions[0]["intent"] in ("schedule", "next_lesson")
        ):
            scores = predictions[2][0]
            result["question"] = QUESTIONS[int(scores.argmax())]
            result["question_confidence"] = float(scores.max())
        if "transitions" in self.params:
            sequence.reconcile(tokens, result)
        if not self.conversation or context != "free":
            return result, ()
        if not history:
            if any(a["intent"] not in ("schedule", "next_lesson") for a in actions):
                return result, ()
            if len(actions) == 1 and confidence >= 0.7 and result["question_confidence"] >= 0.9:
                return result, ()
        turn = self.conversation.predict(tokens, history or dialogue.History())
        original = result
        result = dialogue.combine(result, turn, history)
        if self.recall and history and history.topics:
            recall = self.recall.predict(tokens, history)
            result = memory.resolve(result, recall, history)
            if self.recovery:
                recovery = self.recovery.predict(tokens, history)
                result = memory.recover(result, recovery, history)
            if self.clarifier:
                doubt = self.clarifier.predict(tokens, history)
                result = self.clarifier.resolve(result, tokens, history, doubt)
                return result, (original, turn, recall, recovery, doubt)
        return result, ()
