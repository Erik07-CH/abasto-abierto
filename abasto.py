"""Compare pharmacy transfer plans for a small synthetic inventory snapshot."""

import argparse
import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Lot:
    lot_id: str
    facility: str
    medicine_key: str
    on_hand: int
    committed: int
    reserve: int
    expires_at_hour: int
    verified: bool

    @property
    def transferable(self):
        return max(0, self.on_hand - self.committed - self.reserve)


@dataclass(frozen=True)
class Route:
    origin: str
    destination: str
    lead_hours: int
    cost_mxn: int
    confirmed: bool


@dataclass(frozen=True)
class Request:
    request_id: str
    facility: str
    medicine_key: str
    requested: int
    already_dispensed: int
    reported_at_hour: int
    due_at_hour: int

    @property
    def balance(self):
        return self.requested - self.already_dispensed


@dataclass(frozen=True)
class Option:
    lot_index: int
    route: Route


@dataclass(frozen=True)
class Snapshot:
    at_hour: int
    facilities: dict[str, str]
    lots: tuple[Lot, ...]
    routes: dict[tuple[str, str], Route]
    requests: tuple[Request, ...]


def require_integer(value, label, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label} must be an integer of at least {minimum}")


def require_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be nonempty text")
    if value != value.strip():
        raise ValueError(f"{label} contains surrounding whitespace")


def index_unique(items, key, label):
    indexed = {}
    for item in items:
        identifier = key(item)
        if identifier in indexed:
            raise ValueError(f"Duplicate {label}: {identifier}")
        indexed[identifier] = item
    return indexed


def parse_snapshot(data):
    at_hour = data["at_hour"]
    require_integer(at_hour, "at_hour")
    facilities = data["facilities"]
    if not isinstance(facilities, dict) or not facilities:
        raise ValueError("facilities must map facility IDs to institutions")
    for facility, institution in facilities.items():
        require_text(facility, "facility ID")
        if institution not in ("IMSS", "ISSSTE"):
            raise ValueError(f"{facility} must belong to IMSS or ISSSTE")

    lots = [Lot(**row) for row in data["lots"]]
    for lot in lots:
        require_text(lot.lot_id, "lot_id")
        require_text(lot.medicine_key, f"{lot.lot_id}: medicine_key")
        require_text(lot.facility, f"{lot.lot_id}: facility")
        if lot.facility not in facilities:
            raise ValueError(f"{lot.lot_id}: unknown facility {lot.facility}")
        for field in ("on_hand", "committed", "reserve", "expires_at_hour"):
            require_integer(getattr(lot, field), f"{lot.lot_id}: {field}")
        if lot.committed > lot.on_hand or type(lot.verified) is not bool:
            raise ValueError(f"{lot.lot_id}: invalid commitments or stock verification")
    index_unique(lots, lambda lot: lot.lot_id, "lot")

    routes = [Route(**row) for row in data["routes"]]
    for route in routes:
        require_text(route.origin, "route origin")
        require_text(route.destination, "route destination")
        label = f"{route.origin} → {route.destination}"
        if route.origin not in facilities or route.destination not in facilities:
            raise ValueError(f"{label}: unknown facility")
        if route.origin == route.destination or type(route.confirmed) is not bool:
            raise ValueError(f"{label}: invalid route or confirmation")
        require_integer(route.lead_hours, f"{label}: lead_hours", minimum=1)
        require_integer(route.cost_mxn, f"{label}: cost_mxn")
    routes_by_pair = index_unique(routes, lambda route: (route.origin, route.destination), "route")

    requests = [Request(**row) for row in data["requests"]]
    for request in requests:
        require_text(request.request_id, "request_id")
        require_text(request.medicine_key, f"{request.request_id}: medicine_key")
        require_text(request.facility, f"{request.request_id}: facility")
        if request.facility not in facilities:
            raise ValueError(f"{request.request_id}: unknown facility {request.facility}")
        require_integer(request.requested, f"{request.request_id}: requested", minimum=1)
        for field in ("already_dispensed", "reported_at_hour", "due_at_hour"):
            require_integer(getattr(request, field), f"{request.request_id}: {field}")
        if request.already_dispensed > request.requested:
            raise ValueError(f"{request.request_id}: prior dispensing exceeds the prescription")
        if request.reported_at_hour > at_hour or request.due_at_hour < request.reported_at_hour:
            raise ValueError(f"{request.request_id}: invalid report or deadline")
    index_unique(requests, lambda request: request.request_id, "request")

    pending = [request for request in requests if request.balance]
    if len(pending) > 12 or len(lots) > 12:
        raise ValueError("the sample solver accepts up to 12 pending lines and 12 lots")
    return Snapshot(
        at_hour,
        facilities,
        tuple(sorted(lots, key=lambda lot: lot.lot_id)),
        routes_by_pair,
        tuple(sorted(pending, key=lambda request: (request.reported_at_hour, request.request_id))),
    )


def eligibility_issues(snapshot, request, lot, route):
    if snapshot.facilities[lot.facility] != snapshot.facilities[request.facility]:
        return ["different_institution"]
    if route is None:
        return ["route_not_listed"]
    issues = []
    arrival = snapshot.at_hour + route.lead_hours
    if arrival > request.due_at_hour:
        issues.append("arrival_after_deadline")
    if arrival >= lot.expires_at_hour:
        issues.append("lot_expired_at_arrival")
    if lot.transferable < request.balance:
        issues.append("insufficient_after_commitments_and_reserve")
    if not route.confirmed:
        issues.append("route_unconfirmed")
    if not lot.verified:
        issues.append("stock_unverified")
    return issues


def build_options(snapshot):
    options_by_request = []
    rejected_by_request = []
    for request in snapshot.requests:
        options, rejected = [], []
        for index, lot in enumerate(snapshot.lots):
            if lot.medicine_key != request.medicine_key or lot.facility == request.facility:
                continue
            route = snapshot.routes.get((lot.facility, request.facility))
            issues = eligibility_issues(snapshot, request, lot, route)
            if not issues:
                options.append(Option(index, route))
            else:
                rejected.extend({"lot_id": lot.lot_id, "reason": issue} for issue in issues)
        options.sort(key=lambda option: (
            option.route.lead_hours,
            option.route.cost_mxn,
            snapshot.lots[option.lot_index].expires_at_hour,
            snapshot.lots[option.lot_index].lot_id,
        ))
        options_by_request.append(tuple(options))
        rejected_by_request.append(rejected)
    return tuple(options_by_request), rejected_by_request


def allocate(capacities, option, quantity):
    remaining = list(capacities)
    remaining[option.lot_index] -= quantity
    return tuple(remaining)


def nearest_first(balances, options_by_request, capacities):
    choices = []
    for quantity, options in zip(balances, options_by_request):
        choice = next((option for option in options if capacities[option.lot_index] >= quantity), None)
        if choice is not None:
            capacities = allocate(capacities, choice, quantity)
        choices.append(choice)
    return tuple(choices)


def optimize(balances, options_by_request, capacities):
    """Maximize completed balances, then pieces. Break ties by cost and time."""
    evaluated_states = 0

    @lru_cache(maxsize=None)
    def search(index, remaining):
        nonlocal evaluated_states
        evaluated_states += 1
        if evaluated_states > 50_000:
            raise ValueError("scenario exceeds the exact sample solver's 50,000-state budget")
        if index == len(balances):
            return (0, 0, 0, 0), ()

        quantity = balances[index]
        best = None
        for option in (*options_by_request[index], None):
            if option is None:
                score, later = search(index + 1, remaining)
            else:
                if remaining[option.lot_index] < quantity:
                    continue
                after = allocate(remaining, option, quantity)
                (lines, units, cost, hours), later = search(index + 1, after)
                score = (lines + 1, units + quantity, cost - option.route.cost_mxn,
                         hours - option.route.lead_hours)

            if best is None or score > best[0]:
                best = score, (option, *later)
        return best

    return search(0, capacities)[1]


def summarize_plan(snapshot, choices, options_by_request, rejected_by_request):
    assigned_by_lot = defaultdict(int)
    for request, choice in zip(snapshot.requests, choices):
        if choice is not None:
            assigned_by_lot[snapshot.lots[choice.lot_index].lot_id] += request.balance
    residual = {lot.lot_id: lot.transferable - assigned_by_lot[lot.lot_id] for lot in snapshot.lots}
    confirmation = {"route_unconfirmed", "stock_unverified"}
    records = []
    for request, choice, options, rejected in zip(
        snapshot.requests, choices, options_by_request, rejected_by_request
    ):
        record = {
            "request_id": request.request_id,
            "institution": snapshot.facilities[request.facility],
            "facility": request.facility,
            "medicine_key": request.medicine_key,
            "already_dispensed": request.already_dispensed,
            "original_pending": request.balance,
            "due_at_hour": request.due_at_hour,
            "proposed_units": 0,
            "origin": None,
            "lot_id": None,
            "estimated_arrival_hour": None,
            "cost_mxn": 0,
            "reasons": [],
        }
        if choice is None:
            by_lot = defaultdict(set)
            for item in rejected:
                by_lot[item["lot_id"]].add(item["reason"])
            reasons = {item["reason"] for item in rejected}
            conditional = [lot_id for lot_id, issues in by_lot.items() if issues <= confirmation]
            if request.due_at_hour < snapshot.at_hour:
                status = "deadline_elapsed"
                reasons.add(status)
            elif any(residual[lot_id] >= request.balance for lot_id in conditional):
                status = "requires_verification"
            elif options or conditional:
                status = "competing_demand"
                reasons.add("insufficient_remaining_in_plan")
            else:
                status = "no_eligible_transfer"
            record["reasons"] = sorted(reasons or {"no_matching_external_lot"})
            record["status"] = status
        else:
            lot = snapshot.lots[choice.lot_index]
            record.update(
                status="proposed_transfer",
                proposed_units=request.balance,
                origin=lot.facility,
                lot_id=lot.lot_id,
                estimated_arrival_hour=snapshot.at_hour + choice.route.lead_hours,
                cost_mxn=choice.route.cost_mxn,
            )
        records.append(record)
    return {
        "planned_complete_lines": sum(record["proposed_units"] > 0 for record in records),
        "proposed_units": sum(record["proposed_units"] for record in records),
        "cost_mxn": sum(record["cost_mxn"] for record in records),
        "requests": records,
        "lot_balances": [
            {
                "lot_id": lot.lot_id,
                "on_hand_before": lot.on_hand,
                "on_hand_after_plan": lot.on_hand - assigned_by_lot[lot.lot_id],
                "committed": lot.committed,
                "reserve": lot.reserve,
            }
            for lot in snapshot.lots
        ],
    }


def compare(snapshot):
    options, rejected = build_options(snapshot)
    quantities = tuple(request.balance for request in snapshot.requests)
    capacities = tuple(lot.transferable for lot in snapshot.lots)
    decisions = {
        "nearest_first": nearest_first(quantities, options, capacities),
        "optimized": optimize(quantities, options, capacities),
    }
    plans = {
        name: summarize_plan(snapshot, choices, options, rejected)
        for name, choices in decisions.items()
    }

    backlog = defaultdict(int)
    for request in snapshot.requests:
        backlog[(request.facility, request.medicine_key)] += request.balance
    return {
        "as_of_hour": snapshot.at_hour,
        "pending_lines": len(quantities),
        "pending_units": sum(quantities),
        "additional_planned_complete_lines": (
            plans["optimized"]["planned_complete_lines"] - plans["nearest_first"]["planned_complete_lines"]
        ),
        "original_backlog": [
            {"facility": facility, "medicine_key": key, "pending_units": units}
            for (facility, key), units in sorted(backlog.items())
        ],
        "rejected_options": {
            request.request_id: reasons for request, reasons in zip(snapshot.requests, rejected)
        },
        "plans": plans,
    }


def write_reports(report, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "comparison.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    fields = (
        "plan", "request_id", "institution", "facility", "medicine_key", "already_dispensed",
        "original_pending", "due_at_hour", "proposed_units", "origin", "lot_id",
        "estimated_arrival_hour", "cost_mxn", "status", "reasons",
    )
    with (output_dir / "requests.csv").open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        for name, plan in report["plans"].items():
            for row in plan["requests"]:
                writer.writerow({"plan": name, **row, "reasons": "|".join(row["reasons"])})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path, help="Path to a synthetic JSON scenario")
    parser.add_argument("--output", type=Path, default=Path("build/demo"))
    args = parser.parse_args()
    try:
        data = json.loads(args.scenario.read_text(encoding="utf-8"))
        report = compare(parse_snapshot(data))
        write_reports(report, args.output)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"Unable to run scenario: {error}\n")

    for name, plan in report["plans"].items():
        print(f"{name}: {plan['planned_complete_lines']}/{report['pending_lines']} pending lines, "
              f"{plan['proposed_units']} units, MXN {plan['cost_mxn']} modeled cost")
    print(f"Additional lines proposed by the optimizer: {report['additional_planned_complete_lines']}")
    print(f"Reports: {args.output}")


if __name__ == "__main__":
    main()
