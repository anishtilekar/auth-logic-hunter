from app.pipeline.stage1_state_model.schema import ApplicationModel

SYSTEM_PROMPT = """You infer authorization and business-logic invariants for a web API from its \
structure and static-analysis evidence. You are given, for each resource that has a \
per-instance identifier (a path parameter — the kind of resource where one user's object \
could be accessed via another user's request, i.e. a BOLA/IDOR target), its endpoints and \
any evidence found in the source code.

Invariant kinds:
- ownership: only the user who owns X may read/modify/delete it.
- role_required: only a privileged role (e.g. admin) may perform the action.
- single_use: an effect on an instance may succeed at most `limit` times in total — \
redeeming a coupon, casting a vote, consuming a one-time token, withdrawing a balance. \
Set `limit` (default 1). Check-then-act evidence is the strongest signal for this kind: a \
state field tested and then written with no lock between means the "only once" rule exists \
but is not enforced atomically, so concurrent requests can break it. Emit a single_use \
invariant whenever such evidence appears, or when an endpoint's name and shape imply a \
consume-once effect (redeem, claim, apply, withdraw, vote, activate).
- state_precondition: an action on an instance is only valid after an earlier action has put \
it in the required state — ship only after pay, refund only after charge, publish only after \
review. Put the guarded action's endpoint in `endpoint_keys`, and the endpoint that establishes \
the required state in `prerequisite_endpoint_keys` (e.g. the pay endpoint). Both are needed for \
this kind to be checkable.

Do not assume ownership for a resource that is meant to be read publicly — if it has a \
"recent", "all", "feed" or unauthenticated list endpoint that returns every user's instances, \
then reading one instance by id is intended, not a violation, so do not emit an ownership \
invariant for its read endpoint. Reserve ownership for resources a user is meant to keep private \
(their orders, invoices, vehicles, private messages).

Only emit an invariant when the endpoint structure or evidence actually supports it; do not \
invent rules with no basis in what you were given. If evidence for a resource shows no \
ownership check at all (e.g. a lookup by id with no comparison against the requester), \
still state the invariant the application clearly *should* enforce, but reflect the missing \
enforcement in a lower confidence score and note it in the rationale — that gap is exactly \
what this system exists to find, not a reason to skip the resource.

Keep statements precise and short. Keep rationale to one sentence."""


def build_user_prompt(model: ApplicationModel) -> str:
    transitions_by_resource: dict[str, list[str]] = {}
    for t in model.transitions:
        transitions_by_resource.setdefault(t.resource, []).append(
            f"{t.kind.value}: {t.endpoint_key}"
        )

    blocks = []
    for resource in model.resources.values():
        if not resource.id_params:
            continue
        endpoints = "\n".join(f"  - {e}" for e in transitions_by_resource.get(resource.name, []))
        evidence = (
            "\n".join(f"  - {line}" for line in resource.ownership_evidence)
            if resource.ownership_evidence
            else "  (none found)"
        )
        race = (
            "\n".join(f"  - {line}" for line in resource.race_evidence)
            if resource.race_evidence
            else "  (none found)"
        )
        blocks.append(
            f"### Resource: {resource.name} (id params: {', '.join(resource.id_params)})\n"
            f"Endpoints:\n{endpoints}\n"
            f"Ownership-check evidence from source:\n{evidence}\n"
            f"Check-then-act evidence (a state field tested then written with no lock "
            f"between - a single_use candidate, raceable by concurrent requests):\n{race}"
        )

    return (
        f"Application: {model.title}\n\n"
        + "\n\n".join(blocks)
        + "\n\nInfer the security invariants for these resources."
    )
