import json
import re
from collections.abc import Callable
from datetime import timedelta
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from backend.analytics import calculate_metrics, in_window
from backend.auth import CurrentUser
from backend.db import AppSettings, Database
from backend.models import CheckResult, Incident, as_utc, utc_now
from backend.monitors import ApiModel, owned_monitor

router = APIRouter(prefix="/api/monitors", tags=["insights"])
INVESTIGATION_STEPS = {
    "service_logs": "Review service logs around the failed checks.",
    "deployments": "Compare the incident window with recent deployments or configuration changes.",
    "upstream": "Check dependency health and upstream response times.",
    "timing": "Compare application timing with the recorded response-time trend.",
    "network": "Review connectivity and timeout telemetry for the incident window.",
}


class InsightInput(ApiModel):
    incident_id: int | None = Field(default=None, gt=0)


class Insight(ApiModel):
    summary: str


class ProviderUnavailable(RuntimeError):
    pass


class InsightSelection(BaseModel):
    focus: Literal["availability", "latency"]
    actions: list[str] = Field(min_length=1, max_length=2)

    @field_validator("actions")
    @classmethod
    def approved_actions(cls, choices: list[str]) -> list[str]:
        if len(set(choices)) != len(choices) or any(choice not in INVESTIGATION_STEPS for choice in choices):
            raise ValueError("Choose distinct approved investigation actions.")
        return choices


def grounded_summary(selection: InsightSelection, aggregates: dict) -> str:
    metrics = aggregates["metrics"]
    availability = f"{metrics['successful']} of {metrics['completed']} recorded checks succeeded"
    latency = metrics["average_latency_ms"]
    previous_latency = aggregates["previous_average_latency_ms"]
    facts = [f"{availability} ({metrics['uptime']}% sampled uptime)."]
    if latency is not None:
        facts.append(f"Successful checks averaged {latency} ms.")
    if previous_latency is not None:
        facts.append(f"The preceding sample window averaged {previous_latency} ms.")
    if selection.focus == "latency" and latency is not None:
        facts[0], facts[1] = facts[1], facts[0]
    suggestions = " ".join(INVESTIGATION_STEPS[action] for action in selection.actions)
    return " ".join(facts) + "\n\nSuggested investigation: " + suggestions


def get_insight_provider(settings: AppSettings) -> Callable[[dict], str]:
    secret = settings.gemini_api_key
    model = settings.gemini_model

    def generate(aggregates: dict) -> str:
        if secret is None or not secret.get_secret_value() or not re.fullmatch(r"[a-zA-Z0-9._-]+", model):
            raise ProviderUnavailable
        prompt = (
            "Choose which recorded metric to lead with and up to two plausible investigation steps. "
            "Use only the given observations. Return the requested choices as JSON.\n"
            + json.dumps(aggregates)
        )
        schema = {
            "type": "OBJECT",
            "properties": {
                "focus": {"type": "STRING", "enum": ["availability", "latency"]},
                "actions": {
                    "type": "ARRAY", "minItems": 1, "maxItems": 2,
                    "items": {"type": "STRING", "enum": list(INVESTIGATION_STEPS)},
                },
            },
            "required": ["focus", "actions"],
        }
        try:
            with httpx.Client(timeout=12, trust_env=False, follow_redirects=False) as client:
                response = client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": secret.get_secret_value()},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "maxOutputTokens": 650, "responseMimeType": "application/json", "responseSchema": schema,
                        },
                    },
                )
                response.raise_for_status()
                parts = response.json()["candidates"][0]["content"]["parts"]
                raw_selection = "".join(part["text"] for part in parts if not part.get("thought"))
                selection = InsightSelection.model_validate_json(raw_selection)
                return grounded_summary(selection, aggregates)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
            raise ProviderUnavailable from error

    return generate


Provider = Annotated[Callable[[dict], str], Depends(get_insight_provider)]


@router.post("/{monitor_id}/insights", response_model=Insight)
def incident_insights(
    monitor_id: int, data: InsightInput, user: CurrentUser, db: Database, provider: Provider,
) -> Insight:
    monitor = owned_monitor(db, user.id, monitor_id, include_archived=True)
    query = select(Incident).where(Incident.monitor_id == monitor_id, Incident.kind.in_(("DOWN", "DEGRADED")))
    if data.incident_id is not None:
        query = query.where(Incident.id == data.incident_id)
    incident = db.scalar(query.order_by(Incident.opened_at.desc(), Incident.id.desc()).limit(1))
    if incident is None:
        raise HTTPException(404, "No matching incident for this monitor.")
    opened = as_utc(incident.opened_at)
    end = min(as_utc(incident.closed_at) if incident.closed_at else utc_now(), opened + timedelta(days=7))
    start = opened - timedelta(minutes=4 * monitor.interval_minutes)
    metrics = calculate_metrics(db, monitor.id, start, end)
    if not metrics.completed:
        raise HTTPException(409, "Recorded check history is unavailable for this incident.")
    distribution = db.execute(select(CheckResult.status_code, func.count()).where(
        *in_window(monitor.id, start, end),
    ).group_by(CheckResult.status_code)).all()
    baseline = calculate_metrics(db, monitor.id, start - timedelta(hours=24), start - timedelta(microseconds=1))
    payload = {
        "incident_type": incident.kind,
        "resolution": incident.resolution,
        "metrics": metrics.model_dump(),
        "previous_average_latency_ms": baseline.average_latency_ms,
        "status_counts": {str(status) if status is not None else "no_http_status": count for status, count in distribution},
    }
    db.rollback()
    try:
        return Insight(summary=provider(payload))
    except ProviderUnavailable as error:
        raise HTTPException(503, "Incident summaries are temporarily unavailable.") from error
