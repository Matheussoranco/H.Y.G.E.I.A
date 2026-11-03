"""H.Y.G.E.I.A. command-line interface.

``hygeia import | ask | chat | today | week | trend | log | meals | labs | meds
| goals | shop | mcp-serve | info`` — thin wrappers over the cognitive graph;
all real logic lives in the packages.
"""

from __future__ import annotations

import contextlib
import sys

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

app = typer.Typer(
    name="hygeia",
    help="H.Y.G.E.I.A. — a personal health agent over your own sensor, lab and meal data.",
    no_args_is_help=True,
    add_completion=False,
)
meals_app = typer.Typer(help="Log and review meals.")
labs_app = typer.Typer(help="Read and review laboratory panels.")
meds_app = typer.Typer(help="Medications: schedule, adherence, refills, interactions.")
goals_app = typer.Typer(help="Set and track goals against measured data.")
app.add_typer(meals_app, name="meals")
app.add_typer(labs_app, name="labs")
app.add_typer(meds_app, name="meds")
app.add_typer(goals_app, name="goals")

console = Console()


def _version_callback(value: bool) -> None:
    if value:
        from hygeia import __version__

        # highlight=False: Rich's auto-highlighter otherwise colours the digits
        # of the version and breaks anything parsing `hygeia --version`.
        console.print(f"hygeia {__version__}", highlight=False)
        raise typer.Exit()


@app.callback()
def _main(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show the installed version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """H.Y.G.E.I.A. — a personal health agent over your own data."""


# ---------------------------------------------------------------------------
# Data in
# ---------------------------------------------------------------------------


@app.command("import")
def import_data(
    path: str = typer.Argument(..., help="Export file, or a directory of them."),
) -> None:
    """Import an Apple Health, Google Fit, FHIR, CGM or CSV export."""
    from pathlib import Path

    from hygeia.ingest import ingest_directory, ingest_file

    target = Path(path)
    if not target.exists():
        console.print(f"[red]No such file or directory: {path}[/red]")
        raise typer.Exit(2)

    with console.status(f"importing {target.name}…"):
        summaries = ingest_directory(target) if target.is_dir() else [ingest_file(target)]

    if not summaries:
        console.print("[yellow]Nothing in that directory was recognised.[/yellow]")
        raise typer.Exit(1)

    for summary in summaries:
        console.print(
            f"[green]{Path(summary['file']).name}[/green] ({summary['source']}): "
            f"{summary['observations_added']} new readings "
            f"({summary['duplicates_skipped']} duplicates skipped), "
            f"{summary['sleep']} nights, {summary['workouts']} workouts, "
            f"{summary['labs']} lab panels"
        )
        if summary["unknown_types"]:
            top = ", ".join(f"{k} ×{v}" for k, v in list(summary["unknown_types"].items())[:5])
            console.print(f"  [dim]unmapped: {top}[/dim]")
        for warning in summary["warnings"]:
            console.print(f"  [yellow]{warning}[/yellow]")


@app.command()
def log(
    metric: str = typer.Argument(..., help="e.g. weight, systolic_bp, mood."),
    value: float = typer.Argument(...),
    unit: str = typer.Option("", "--unit", "-u", help="Defaults to the canonical unit."),
    at: str = typer.Option("", "--at", help="ISO timestamp; defaults to now."),
) -> None:
    """Record a single measurement."""
    from hygeia.tools.health_tools import log_metric

    result = log_metric(metric, value, unit, at)
    if not result["ok"]:
        console.print(f"[red]{result['error']}[/red]")
        console.print(f"[dim]known metrics: {', '.join(result['known'])}…[/dim]")
        raise typer.Exit(2)
    console.print(
        f"[green]Logged[/green] {result['metric']} = {result['value']:g} "
        f"{result['unit']} at {result['at']}"
    )


@app.command()
def symptom(
    name: str = typer.Argument(..., help="What you are feeling."),
    severity: int = typer.Option(5, "--severity", "-s", min=0, max=10),
    notes: str = typer.Option("", "--notes", "-n"),
) -> None:
    """Record a symptom (and run the red-flag screen over it)."""
    from hygeia.tools.health_tools import log_symptom

    result = log_symptom(name, severity, notes)
    if result["triage_level"] in {"emergency", "urgent"}:
        console.print(Markdown(result["message"]))
    else:
        console.print(f"[green]Recorded[/green] {name} (severity {severity}/10)")


# ---------------------------------------------------------------------------
# Data out
# ---------------------------------------------------------------------------


@app.command()
def ask(question: str) -> None:
    """Ask a question about your own data."""
    from hygeia.core.graph import run_cycle

    state = run_cycle(question, mode="ask")
    console.print(Markdown(state.get("answer", "")))
    console.print(f"[dim]expert: {state.get('answer_expert', '?')}[/dim]")


@app.command()
def chat() -> None:
    """Interactive conversation grounded in your vault (Ctrl-C to end)."""
    from hygeia.chat import ChatSession

    session = ChatSession()
    console.print("[bold]HYGEIA[/bold] — ask about your data. Ctrl-C to end.")
    try:
        while True:
            message = typer.prompt("you")
            console.print(Markdown(session.send(message)))
    except (KeyboardInterrupt, typer.Abort):
        console.print("\n[dim]session ended[/dim]")


@app.command()
def today() -> None:
    """Today's briefing: what happened, what stands out, what to do."""
    from hygeia.core.graph import run_cycle

    with console.status("building today's briefing…"):
        state = run_cycle("", mode="briefing")
    console.print(Markdown(state.get("answer", "")))


@app.command()
def week() -> None:
    """The weekly review: trends, anomalies, and a plan."""
    from hygeia.core.graph import run_cycle

    with console.status("building the weekly review…"):
        state = run_cycle("", mode="review")
    console.print(Markdown(state.get("answer", "")))


@app.command()
def trend(
    metric: str = typer.Argument(..., help="Canonical metric, e.g. resting_heart_rate."),
    days: int = typer.Option(28, "--days", "-d", min=2),
) -> None:
    """Show the trend for one metric."""
    from hygeia.tools.health_tools import metric_trend

    result = metric_trend(metric, days)
    if not result["ok"]:
        console.print(f"[yellow]{result['error']}[/yellow]")
        raise typer.Exit(1)
    console.print(f"[bold]{result['summary']}[/bold]")
    for line in result["evidence"]:
        console.print(f"[dim]· {line}[/dim]")


@app.command()
def correlate(
    metric: str = typer.Argument(..., help="Metric to find associations for."),
    days: int = typer.Option(90, "--days", "-d"),
    max_lag: int = typer.Option(1, "--max-lag", help="Also test 1..N day lags."),
) -> None:
    """Find metrics associated with a target metric."""
    from hygeia.tools.health_tools import find_correlations

    result = find_correlations(metric, days, max_lag)
    if not result["results"]:
        console.print(f"[yellow]No meaningful associations found for {metric}.[/yellow]")
        console.print(f"[dim]{result['note']}[/dim]")
        return
    table = Table(title=f"Associated with {metric}", show_header=True)
    table.add_column("metric")
    table.add_column("r", justify="right")
    table.add_column("n", justify="right")
    table.add_column("lag", justify="right")
    for entry in result["results"]:
        table.add_row(entry["with"], f"{entry['r']:+.2f}", str(entry["n"]), f"{entry['lag_days']}d")
    console.print(table)
    console.print(f"[dim]{result['note']}[/dim]")
    console.print(f"[dim]{result['results'][0]['caveat']}[/dim]")


@app.command()
def metrics() -> None:
    """List every metric with data in the vault."""
    from hygeia.tools.health_tools import list_metrics

    result = list_metrics()
    if not result["metrics"]:
        console.print("[yellow]The vault is empty. Start with `hygeia import <file>`.[/yellow]")
        return
    table = Table(title="Metrics in your vault", show_header=True)
    table.add_column("metric")
    table.add_column("label")
    table.add_column("readings", justify="right")
    for entry in result["metrics"]:
        table.add_row(entry["metric"], entry["label"], f"{entry['readings']:,}")
    console.print(table)


# ---------------------------------------------------------------------------
# Meals
# ---------------------------------------------------------------------------


@meals_app.command("add")
def meals_add(
    description: str = typer.Argument(..., help='e.g. "2 eggs, 80g oatmeal and a banana".'),
    photo: str = typer.Option("", "--photo", "-p", help="Also estimate from a photo."),
) -> None:
    """Log a meal from text (and optionally a photo)."""
    from hygeia.vault.store import get_vault
    from hygeia.vision.meal import estimate_meal, meal_markdown

    meal = estimate_meal(description, photo or None)
    get_vault().add_meal(meal)
    console.print(Markdown(meal_markdown(meal)))


@meals_app.command("list")
def meals_list(days: int = typer.Option(7, "--days", "-d")) -> None:
    """Recent meals and their totals."""
    from datetime import datetime, timedelta

    from hygeia.core.records import local_ts
    from hygeia.vault.store import get_vault

    meals = get_vault().meals(since=datetime.now() - timedelta(days=days))
    if not meals:
        console.print(f"[yellow]No meals logged in the last {days} days.[/yellow]")
        return
    table = Table(show_header=True)
    table.add_column("when")
    table.add_column("kind")
    table.add_column("items")
    table.add_column("kcal", justify="right")
    table.add_column("protein", justify="right")
    for meal in meals:
        totals = meal.totals()
        table.add_row(
            local_ts(meal.ts).strftime("%m-%d %H:%M"),
            meal.kind,
            ", ".join(i.name for i in meal.items[:3]) or "—",
            f"{totals['kcal']:.0f}",
            f"{totals['protein_g']:.0f} g",
        )
    console.print(table)


# ---------------------------------------------------------------------------
# Labs
# ---------------------------------------------------------------------------


@labs_app.command("read")
def labs_read(path: str = typer.Argument(..., help="PDF, image, or text file.")) -> None:
    """Read a lab report into the vault."""
    from hygeia.vault.store import get_vault
    from hygeia.vision.lab_report import panel_markdown, read_lab_report

    with console.status(f"reading {path}…"):
        panel = read_lab_report(path)
    if not panel.results:
        console.print(
            "[yellow]No results could be read.[/yellow] Install the vision extra "
            "(`pip install -e '.[vision]'`) for scanned documents."
        )
        raise typer.Exit(1)
    get_vault().add_lab_panel(panel)
    console.print(Markdown(panel_markdown(panel)))


@labs_app.command("list")
def labs_list() -> None:
    """Lab panels on file."""
    from hygeia.vault.store import get_vault

    panels = get_vault().lab_panels()
    if not panels:
        console.print("[yellow]No lab panels stored.[/yellow]")
        return
    table = Table(show_header=True)
    table.add_column("collected")
    table.add_column("panel")
    table.add_column("results", justify="right")
    table.add_column("abnormal", justify="right")
    for panel in panels:
        table.add_row(
            panel.collected.isoformat(),
            panel.panel_name or "—",
            str(len(panel.results)),
            str(len(panel.abnormal())),
        )
    console.print(table)


# ---------------------------------------------------------------------------
# Medications
# ---------------------------------------------------------------------------


@meds_app.command("add")
def meds_add(
    name: str = typer.Argument(...),
    dose: float = typer.Option(0.0, "--dose"),
    unit: str = typer.Option("mg", "--unit"),
    # Typer's whole API is call-in-default; the list is read, never mutated.
    at: list[str] = typer.Option(  # noqa: B008
        [], "--at", help="Time of day, repeatable: --at 08:00"
    ),
    quantity: float = typer.Option(0.0, "--quantity", help="Units on hand, for refill forecasts."),
    prescription: bool = typer.Option(False, "--prescription"),
) -> None:
    """Add a medication or supplement."""
    from datetime import date as _date

    from hygeia.core.records import Medication
    from hygeia.vault.store import get_vault

    medication = Medication(
        name=name,
        dose=dose,
        unit=unit,
        schedule=list(at),
        prescription=prescription,
        quantity_on_hand=quantity or None,
        # Tracking starts when you add it. Leaving this unset makes adherence
        # count every day of the window as a missed dose, so a medication added
        # this morning reports 0% over the last month.
        started=_date.today(),
    )
    get_vault().add_medication(medication)
    console.print(f"[green]Added[/green] {name} ({medication.id})")


@meds_app.command("take")
def meds_take(
    medication_id: str = typer.Argument(..., help="Medication id from `hygeia meds list`."),
    slot: str = typer.Option("", "--at", help="Which scheduled slot this was."),
) -> None:
    """Record a dose as taken."""
    from hygeia.core.records import DoseEvent
    from hygeia.vault.store import get_vault

    get_vault().add_dose(DoseEvent(medication_id=medication_id, taken=True, scheduled_for=slot))
    console.print("[green]Recorded.[/green]")


@meds_app.command("list")
def meds_list() -> None:
    """Active medications."""
    from hygeia.vault.store import get_vault

    medications = get_vault().medications(active_only=True)
    if not medications:
        console.print("[yellow]No medications recorded.[/yellow]")
        return
    table = Table(show_header=True)
    table.add_column("id")
    table.add_column("name")
    table.add_column("dose")
    table.add_column("schedule")
    table.add_column("on hand", justify="right")
    for medication in medications:
        table.add_row(
            medication.id,
            medication.name,
            f"{medication.dose:g} {medication.unit}" if medication.dose else "—",
            ", ".join(medication.schedule) or "—",
            f"{medication.quantity_on_hand:g}" if medication.quantity_on_hand else "—",
        )
    console.print(table)


@meds_app.command("review")
def meds_review(days: int = typer.Option(30, "--days", "-d")) -> None:
    """Adherence, refills, interactions and what is still due today."""
    from hygeia.meds.interactions import check_vault, interactions_markdown
    from hygeia.tools.shopping_tools import medication_review

    summary = medication_review(days)
    if not summary["medications"]:
        console.print("[yellow]No medications recorded.[/yellow]")
        return
    for entry in summary["adherence"]:
        console.print(f"· {entry['summary']}")
    for entry in summary["refills"]:
        colour = "red" if entry["reorder_now"] else "dim"
        console.print(f"[{colour}]· {entry['summary']}[/{colour}]")
    if summary["due_today"]:
        pending = ", ".join(
            f"{d['name']} at {d['at']}{' (overdue)' if d['overdue'] else ''}"
            for d in summary["due_today"]
        )
        console.print(f"\n[bold]Still due today:[/bold] {pending}")
    console.print()
    console.print(Markdown(interactions_markdown(check_vault())))


# ---------------------------------------------------------------------------
# Goals & shopping
# ---------------------------------------------------------------------------


@goals_app.command("add")
def goals_add(
    metric: str = typer.Argument(...),
    target: float = typer.Argument(...),
    by: str = typer.Option("", "--by", help="ISO date to reach it by."),
    note: str = typer.Option("", "--note"),
) -> None:
    """Create a goal, seeded with your current baseline."""
    from hygeia.coach.goals import create
    from hygeia.core.records import parse_date

    parsed_by = parse_date(by) if by else None
    if by and parsed_by is None:
        raise typer.BadParameter(f"invalid date: {by}", param_hint="--by")
    goal = create(metric, target, parsed_by, note=note)
    baseline = f"{goal.baseline:g}" if goal.baseline is not None else "no baseline yet"
    console.print(
        f"[green]Goal set[/green]: {goal.metric} → {goal.target:g} "
        f"({goal.direction}, from {baseline})"
    )


@goals_app.command("list")
def goals_list() -> None:
    """Progress on active goals."""
    from hygeia.coach.goals import goals_markdown, review

    console.print(Markdown(goals_markdown(review())))


@app.command()
def shop(
    budget: float = typer.Option(0.0, "--budget", "-b", help="Overrides the configured budget."),
    approve: bool = typer.Option(False, "--approve", help="Record your approval of the basket."),
) -> None:
    """Propose a shopping basket derived from your data. Never orders anything."""
    from hygeia.shopping.cart import approve as approve_basket
    from hygeia.shopping.cart import build, markdown, save

    basket = build(budget=budget or None)
    console.print(Markdown(markdown(basket)))
    if approve and basket.items and typer.confirm("Approve this basket?", default=False):
        approve_basket(basket, confirmed=True)
        save(basket)
        console.print(
            "[green]Approved and saved.[/green] Buy it yourself — HYGEIA does not place orders."
        )


# ---------------------------------------------------------------------------
# Meta
# ---------------------------------------------------------------------------


@app.command()
def scope() -> None:
    """The rules HYGEIA operates under."""
    from hygeia.safety.constitution import constitution_markdown

    console.print(Markdown(constitution_markdown()))


@app.command()
def privacy() -> None:
    """What leaves this machine, and what does not."""
    from hygeia.config import settings
    from hygeia.llm.client import get_client
    from hygeia.vision.ocr import capabilities

    client = get_client()
    table = Table(title="Privacy posture", show_header=False)
    table.add_row("LLM backend", f"{client.name} (hosted: {client.hosted})")
    table.add_row("local_only", str(settings.privacy.local_only))
    table.add_row("redact_before_egress", str(settings.privacy.redact_before_egress))
    table.add_row("allow_image_egress", str(settings.privacy.allow_image_egress))
    table.add_row("log_egress", str(settings.privacy.log_egress))
    table.add_row("Vault", str(settings.vault_path()))
    console.print(table)
    console.print(f"[dim]vision routes available: {capabilities()}[/dim]")
    console.print(
        "[dim]The vault is a local SQLite file. No code in this package uploads it.[/dim]"
    )


@app.command("mcp-serve")
def mcp_serve() -> None:
    """Run the MCP stdio server (for Claude Code / Claude Desktop)."""
    from hygeia.mcp import serve

    serve()


@app.command()
def info() -> None:
    """Backend, vault and configuration status."""
    from hygeia.config import settings
    from hygeia.llm.client import get_client
    from hygeia.tools import build_default_registry
    from hygeia.vault.store import get_vault

    client = get_client()
    stats = get_vault().stats()
    table = Table(title="H.Y.G.E.I.A. status", show_header=False)
    table.add_row("LLM provider", settings.llm.provider)
    table.add_row("Active backend", client.name)
    table.add_row("Backend available", str(client.available))
    table.add_row("Default model", settings.llm.model)
    table.add_row("Data dir", str(settings.data_dir()))
    table.add_row("Vault", stats["path"])
    table.add_row("Observations", f"{stats['observations']:,}")
    table.add_row("Metrics", str(stats["metrics"]))
    table.add_row("Documents", str(stats["documents"]) or "none")
    span = f"{stats['first'][:10]} → {stats['last'][:10]}" if stats["first"] else "—"
    table.add_row("Span", span)
    table.add_row("Tools", str(len(build_default_registry().names())))
    console.print(table)


def main() -> None:
    # Windows consoles default to a legacy codepage (cp1252), and essentially
    # every command here prints non-ASCII: en-dashes in reference ranges, µg
    # and °C in units, arrows in trend summaries, accented food names, and
    # Rich's own spinner glyphs. Without this, the first such character aborts
    # the command with UnicodeEncodeError — `hygeia trend` dies halfway through
    # printing a correct answer. Same fix as the MCP server's stdio loop.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            with contextlib.suppress(OSError, ValueError):  # exotic streams
                stream.reconfigure(encoding="utf-8", errors="replace")
    app()


if __name__ == "__main__":
    main()
