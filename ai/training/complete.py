import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter

from ai.model import slot_chains
from ai.runtime import Model
from ai.training import blend, refine
from ai.training.calibration import fit_implicit, fit_retention, implicit_samples, retention_samples
from ai.training.core import reviewed_examples
from ai.training.corpus import DATA, dataset
from ai.training.dialogue.history.train import fit as fit_links
from ai.training.dialogue.implicit.data import build as link_examples
from ai.training.dialogue.opening.train import train as fit_resume
from ai.training.dialogue.resume.data import build as resume_examples
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


@dataclass(frozen=True)
class Tuning:
    epochs: int
    rate: float
    dropout: float = 0.0
    retention: float = 0.0


@dataclass(frozen=True)
class Recipe:
    structured: Tuning = Tuning(5, 0.002)
    primary: Tuning = Tuning(4, 0.0009, 0.12)
    companion: Tuning = Tuning(5, 0.0016, 0.28)
    retention: Tuning = Tuning(4, 0.00085, 0.13, 0.36)
    implicit: Tuning = Tuning(3, 0.00065, 0.14, 0.45)
    batch: int = 192
    seed: int = 42
    variants: int = 12
    resume_seed: int = 3613
    resume_epochs: int = 11
    link_seed: int = 3701
    link_epochs: int = 7


def dialogue_reader(base):
    excluded = {"track_clause", "track_clause.bias", "slot_edges"}
    return Model({k: v for k, v in base.params.items() if k not in excluded}, base.vocab)


def add_retention(core, previous, recipe):
    anchor = Model(previous.params, previous.vocab)
    base = core.with_components(anchor=anchor)
    train, dev = resume_examples(recipe.resume_seed)
    branch, epoch, validation = fit_resume(train, dev, recipe.resume_seed, recipe.resume_epochs)
    weights, calibration = fit_retention(base, retention_samples(recipe.resume_seed))
    model = base.with_components(resumer=branch, calibration_weights=weights)
    return model, dict(
        epoch=epoch,
        train=len(train),
        dev=len(dev),
        validation=validation,
        anchor=anchor.version,
        calibration=calibration,
    )


def add_references(core, recipe):
    train, dev = link_examples(recipe.link_seed)
    epoch, results, branch = fit_links(
        train, dev, recipe.link_seed, recipe.link_epochs, long=True, reliability=True
    )
    raw = core.with_components(implicit=branch, calibration_weights=None)
    estimator, calibration = fit_implicit(raw, implicit_samples(recipe.link_seed))
    model = raw.with_components(estimator=estimator)
    return model, dict(
        epoch=epoch, train=len(train), dev=len(dev), validation=results, calibration=calibration
    )


def complete(base, train, dev, recipe=Recipe()):
    if not base.shorthand or base.anchor or base.estimator:
        raise ValueError("expected the checkpoint after university shorthand training")
    stages = {}
    edges = slot_chains.estimate(train)

    def tune(name, source, settings):
        print(f"Training {name}", flush=True)
        core, epoch, scores = refine.fit(
            source,
            train,
            dev,
            recipe.seed,
            settings.epochs,
            recipe.batch,
            settings.rate,
            settings.dropout,
            settings.retention,
        )
        core = core.with_components(params={**core.params, "slot_edges": edges})
        stages[name] = dict(base=source.version, version=core.version, selected_epoch=epoch, scores=scores)
        return core

    structured = tune("structured", base, recipe.structured)
    primary = tune("primary", structured, recipe.primary)
    companion = tune("companion", structured, recipe.companion)
    mixed, score, shares = blend.select(primary, structured, companion, dev)
    mixed = mixed.with_components(reader=dialogue_reader(base))
    stages["blend"] = dict(version=mixed.version, validation=score, shares=shares)
    retained = tune("retention", mixed, recipe.retention)
    retained, stages["resume"] = add_retention(retained, mixed, recipe)
    final = tune("implicit", retained, recipe.implicit)
    model, stages["references"] = add_references(final, recipe)
    return model, stages


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("use a new output directory")
    recipe = Recipe()
    start = perf_counter()
    base = Model.load(args.base)
    train, dev = dataset(recipe.seed, recipe.variants, reviewed=reviewed_examples())
    model, stages = complete(base, train, dev, recipe)
    report = dict(
        base=base.version,
        version=model.version,
        train=len(train),
        validation=len(dev),
        recipe=asdict(recipe),
        stages=stages,
        seconds=round(perf_counter() - start, 2),
        peak_memory_bytes=peak_memory_bytes(),
        corpus_hash=corpus_digest(),
        calibration_hash=digest((DATA / "calibration").glob("*.txt")),
    )
    args.out.mkdir(parents=True)
    path = args.out / "model.npz"
    model.save(path)
    if Model.load(path).version != model.version:
        raise ValueError("model did not round-trip")
    (args.out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(model.version)


if __name__ == "__main__":
    main()
