"""One automatic attempt per handoff. Further attempts need an explicit durable command."""

from __future__ import annotations

from factorlab.jobs import bridge, providers


def prepare_job(runtime, payload: dict) -> tuple[dict, bool]:
    """Remove one-time consent before persisting a configuration or taking its hash."""
    data = dict(payload)
    consent = data.pop("confirm_calls", False)
    if type(consent) is not bool:
        raise ValueError("INVALID_CONFIRMATION")
    cfg = runtime.registry.validate(data, runtime.options)
    design = cfg.get("design")
    if not design:
        return cfg, False
    automatic = []
    for pid in set(design["roles"].values()) - {"", "manual"}:
        profile = runtime.registry.profile(pid)
        if profile["mode"] != "manual":
            automatic.append(profile)
    if not automatic:
        return cfg, False
    if not providers.calls_enabled():
        raise ValueError("MODEL_CALLS_DISABLED")
    if not consent:
        raise ValueError("MODEL_CONFIRMATION_REQUIRED")
    for profile in automatic:
        runtime.registry.require_enabled(profile)
        providers.require_ready(profile)
    pins = {}
    eligible = _initial_profiles_with_budget(design)
    for profile in automatic:
        if profile["mode"] == "compatible" or (
            profile["mode"] == "cli" and profile["id"] in eligible
        ):
            pins[profile["id"]] = providers.endpoint_pin(profile)
    if design.get("service_pins", pins) != pins:
        raise ValueError("ENDPOINT_CHANGED")
    if pins:
        design["service_pins"] = pins
    return cfg, True


def _calls(runtime, rid):
    from factorlab.jobs import call_log

    return call_log.list_calls(runtime.registry.path.parent, rid)


def recover(runtime):
    from factorlab.jobs import call_log

    def committed(cid):
        reply = runtime.jobs.receipt("model-" + cid)
        return bool(reply and reply.get("ok"))

    call_log.recover(runtime.state, committed=committed)


def _limit_reached(design: dict, calls: list[dict], role: str) -> bool:
    shared = design["max_calls"]
    limit = design.get("role_limits", {}).get(role, shared)
    return len(calls) >= shared or sum(c["role"] == role for c in calls) >= limit


def _initial_profiles_with_budget(design: dict) -> set[str]:
    return {
        pid for role, pid in design["roles"].items()
        if not _limit_reached(design, [], role)
    }


def _retry_pin(state, design: dict, profile: dict, last: dict) -> str:
    """Preserve the starting target or the last explicitly chosen replacement."""
    from factorlab.jobs import call_log

    pid = profile["id"]
    pin = design.get("service_pins", {}).get(pid, "")
    if not pin and pid == last["profile_id"] and profile["mode"] in ("cli", "compatible"):
        pin = call_log.service_pin(state, last["id"])
        if not pin:
            raise ValueError("CHANNEL_REVISION_STALE" if profile["mode"] == "cli" else "ENDPOINT_CHANGED")
    if pin or pid in _initial_profiles_with_budget(design):
        providers.verify_pin(profile, pin)
        return pin
    # An explicit switch may select a CLI that only had zero-budget roles
    # at startup. Pin it for this attempt without changing the other roles.
    return providers.endpoint_pin(profile)


def _reported_stages(jobs, stages: list[dict], calls: list[dict]) -> list[dict]:
    """Keep the initial assignment and identify the accepted reply separately."""
    responded = {}
    for call in calls:
        # The Jobs receipt may already be durable while finish() is still pending.
        if call["state"] == "success" or (
            call["state"] == "running"
            and (jobs.receipt("model-" + call["id"]) or {}).get("ok")
        ):
            responded[call["handoff_id"]] = call["profile_id"]
    return [
        dict(stage, reply_profile_id=responded.get(stage["handoff_id"], "manual"))
        for stage in stages
    ]


_MANUAL = providers.CHANNEL_ERRORS | {"disabled", "manual_required"}


def model_detail(runtime, row):
    hand = row.get("handoff")
    if hand:
        status = runtime.registry.handoff_status(hand["handoff_id"])
        row = {**row, "bridge_status": "manual_required" if status in _MANUAL else status}
    cfg = row["config"]
    if "design" not in cfg:
        return row
    ids = set(cfg["design"]["roles"].values()) - {"", "manual"}
    calls = _calls(runtime, row["run_id"])
    profiles = [runtime.registry.profile(pid) for pid in sorted(ids)]
    if hand and row["state"] == "waiting":
        current = hand["context"].get("profile_id")
        if any(p["id"] == current and p["mode"] != "manual" for p in profiles):
            if not providers.calls_enabled():
                row.update(bridge_status="manual_required", bridge_reason="MODEL_CALLS_DISABLED")
            elif not runtime.registry.granted(row):
                row.update(bridge_status="manual_required", bridge_reason="MODEL_CONFIRMATION_REQUIRED")
            elif status in providers.CHANNEL_ERRORS:
                row["bridge_reason"] = status
            elif status == "disabled":
                row.update(bridge_status="manual_required", bridge_reason="AGENT_DISABLED")
            elif status == "manual_required" and _limit_reached(cfg["design"], calls, hand["context"]["role"]):
                row["bridge_reason"] = "CALL_LIMIT"
    stages = _reported_stages(runtime.jobs, row["stages"], calls)
    return {**row, "model_profiles": profiles, "model_calls": calls, "stages": stages}


def queue(runtime, db, payload, command_id, actor):
    if (
        set(payload)
        != {"run_id", "profile_id", "handoff_id", "previous_id", "expected_revision"}
        or type(payload["expected_revision"]) is not int
        or not all(
            isinstance(v, str) and 0 < len(v) <= 200
            for k, v in payload.items()
            if k != "expected_revision"
        )
    ):
        raise ValueError("INVALID_HANDOFF")
    if not providers.calls_enabled():
        raise ValueError("MODEL_CALLS_DISABLED")
    row = runtime.jobs.detail(payload["run_id"])
    if not runtime.registry.granted(row):
        raise ValueError("MODEL_CONFIRMATION_REQUIRED")
    if row["state"] != "waiting" or row["revision"] != payload["expected_revision"]:
        raise ValueError("STALE_REVISION")
    key = payload["handoff_id"]
    runtime.verify_handoff(row, key)
    cfg = row["config"]
    if "design" not in cfg:
        raise ValueError("INVALID_HANDOFF")
    calls = _calls(runtime, row["run_id"])
    last = calls[-1] if calls else {}
    status = db.execute("SELECT state FROM attempts WHERE id=?", (key,)).fetchone()
    if (
        not status
        or status[0] not in _MANUAL
        or last.get("id") != payload["previous_id"]
        or last.get("handoff_id") != key
        or last.get("state") not in ("failed", "interrupted")
    ):
        raise ValueError("STALE_ATTEMPT")
    design = cfg["design"]
    role = row["handoff"]["context"]["role"]
    if _limit_reached(design, calls, role):
        raise ValueError("CALL_LIMIT")
    p = runtime.registry.profile(payload["profile_id"])
    runtime.registry.require_enabled(p)
    providers.require_ready(p)
    pin = _retry_pin(runtime.state, design, p, last)
    db.execute(
        "INSERT INTO model_retries VALUES(?,?,?,?,?,?)",
        (key, p["id"], last["id"], command_id, actor, pin),
    )
    db.execute("UPDATE attempts SET state='queued' WHERE id=?", (key,))
    return row["run_id"], dict(ok=True, run_id=row["run_id"], state="queued")


def _reserve(runtime, run, pid):
    """Commit consumption of a retry only after the ledger has reserved its call.

    A crash before begin commits leaves the original command queued. If only
    the ledger committed, its previous_id guard prevents another reservation.
    No registry transaction spans an actual model request.
    """
    from factorlab.jobs import call_log

    registry = runtime.registry
    key = run["handoff"]["handoff_id"]
    with registry._db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM model_retries WHERE handoff=?", (key,)
        ).fetchone()
        retry = dict(row) if row else {}
        if (
            not retry
            and not db.execute(
                "INSERT OR IGNORE INTO attempts VALUES(?,'requested')", (key,)
            ).rowcount
        ):
            return None
        history = _calls(runtime, run["run_id"])
        record = None
        fallback = "manual_required"
        if not retry or (history and history[-1]["id"] == retry["previous_id"]):
            try:
                profile = registry.profile(retry.get("profile_id", pid))
                registry.require_enabled(profile)
                if profile["mode"] == "cli":
                    # Directory changes are known without running a command. Do not
                    # consume budget until this selection is still eligible to launch.
                    providers.require_ready(profile)
                pins = run["config"].get("design", {}).get("service_pins", {})
                pin = retry.get("pin", pins.get(pid, ""))
                # Failed calls do not advance Jobs.revision.
                record = call_log.begin(
                    registry.path.parent,
                    dict(run, revision=len(history)),
                    profile,
                    command_id=retry.get("command_id", ""),
                    actor=retry.get("actor", "system"),
                    previous_id=retry.get("previous_id", ""),
                    service_pin=pin,
                )
            except ValueError as exc:
                if str(exc) in providers.CHANNEL_ERRORS:
                    fallback = str(exc)
                elif str(exc) == "AGENT_DISABLED":
                    fallback = "disabled"
                if str(exc) in {"CALL_LOG_INVALID", "INVALID_STATE"}:
                    raise
        if retry:
            db.execute(
                "DELETE FROM model_retries WHERE handoff=? AND command_id=?",
                (key, retry["command_id"]),
            )
        db.execute(
            "UPDATE attempts SET state=? WHERE id=?",
            ("requested" if record else fallback, key),
        )
    registry.notify("jobs", runtime.jobs.list(), force=True)
    if record:
        return run, profile, record, pin
    return None


def _claim(runtime, rid):
    registry = runtime.registry
    with registry._commands:
        run = runtime.jobs.detail(rid)
        hand = run["handoff"]
        if run["state"] != "waiting" or not hand:
            return
        if not providers.calls_enabled() or not registry.granted(run):
            return
        key = hand["handoff_id"]
        if registry.handoff_status(key) in _MANUAL:
            return
        registry.validate(run["config"], runtime.options)
        ctx = hand["context"]
        pid = ctx["profile_id"]
        if not pid or pid == "manual" or registry.profile(pid)["mode"] == "manual":
            return
        runtime.check_binding()
        runtime.verify_handoff(run, key)
        return _reserve(runtime, run, pid)


def advance(runtime):
    from factorlab.jobs import call_log

    from . import planning

    if not providers.calls_enabled():
        return
    runtime.check_scope()
    registry = runtime.registry
    for item in runtime.jobs.list():
        if item["state"] != "waiting":
            continue
        try:
            claimed = _claim(runtime, item["run_id"])
        except (ValueError, KeyError):
            continue
        if not claimed:
            continue
        run, profile, record, pin = claimed
        handoff = run["handoff"]
        config = run["config"]
        key = handoff["handoff_id"]
        ctx = handoff["context"]
        handoff["allowed_params"] = ctx["binding"]["allowed"]
        # Only the analyst receives a compact numeric history.
        if ctx["role"] == "analyst":
            ctx["history"] = [
                f"trial {n}: {t['score']}" for n, t in enumerate(run["trials"][-12:], 1)
                if t["score"] is not None
            ]
        error = ""
        bridge.last_cost.set(None)
        try:
            ctx["summary"] = planning.model_summary(ctx)
            ctx["directions"] = planning.model_directions(config, ctx)
            registry.require_enabled(profile)
            providers.verify_pin(profile, pin)
            registry.require_enabled(profile)
            try:
                proposal = bridge.request_proposal(profile, handoff, config)
            finally:
                cost = bridge.last_cost.get()
                if cost is not None:
                    call_log.record_cost(runtime.state, record["id"], cost)
            runtime.check_binding()
            registry.dispatch(
                runtime,
                "jobs",
                "reply",
                dict(run_id=run["run_id"], handoff_id=key, proposal=proposal),
                "model-" + record["id"],
                actor="model-" + profile["id"][:12],
            )
        except Exception as exc:
            code = str(exc)
            error = (
                code
                if code in providers.CHANNEL_ERRORS or code in {
                    "AGENT_DISABLED",
                    "ENDPOINT_CHANGED",
                    "MODEL_UNAVAILABLE",
                    "AUTH_MISSING",
                    "INVALID_NOTE",
                    "INVALID_REVIEW",
                    "INVALID_PARAMS",
                    "HANDOFF_MISMATCH",
                }
                else "MODEL_FAILED"
            )
        call_log.finish(
            registry.path.parent,
            record["id"],
            error=error,
            cost_usd=bridge.last_cost.get(),
        )
        registry.handoff_status(key, "manual_required" if error else "closed")
        registry.notify("jobs", runtime.jobs.list(), force=True)
