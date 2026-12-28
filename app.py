import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import agents as network

root = Path(__file__).parent
database = root / "runs.sqlite"
delay = 1.6
app = FastAPI(title="Relay")


class Request(BaseModel):
    scenario: Literal["Standard", "Impersonation", "Fake reviews", "Bad work"] = "Standard"
    days: int = Field(default=12, ge=0, le=120)
    window: int = Field(default=30, ge=1, le=90)


@contextmanager
def transaction():
    db = sqlite3.connect(database)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, data TEXT)")
            yield db
    finally:
        db.close()


def read(db, key):
    row = db.execute("SELECT data FROM runs WHERE id=?", (key,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown run")
    return json.loads(row[0])


def save(db, run):
    db.execute("INSERT OR REPLACE INTO runs VALUES (?,?)", (run["id"], json.dumps(run)))


def event(run, actor, message, kind="info"):
    run["events"].append(dict(actor=actor, message=message, kind=kind, time=time.strftime("%H:%M:%S")))


def adjust(run, agent, delta, reason):
    score = run["scores"][agent.name]
    new = max(0, min(100, score + delta))
    run["scores"][agent.name] = new
    event(run, agent.name, f"{reason} · Trust {score} → {new}", "bad" if delta < 0 else "good")


def finish(run, team):
    reader, writer, reviewer = team
    valid, reason = network.review(run)
    run["reason"] = reason
    event(run, reviewer.name, reason, "good" if valid else "bad")
    if "rejected" not in run:
        adjust(run, reader, 1, "Policy located")
    adjust(run, reviewer, 1, "Review completed")
    receipt = dict(reviewer=reviewer, writer=writer, verified=valid, credited=False)
    if valid and network.feedback_allowed(reviewer, writer, receipt):
        adjust(run, writer, 3, "Verified assignment")
        receipt["credited"] = True
        run["status"] = "Awaiting approval"
    else:
        adjust(run, writer, -15, "Unsupported decision blocked")
        run["status"] = "Blocked"
        replacement, ranking = network.discover(1, run["scores"], run["scenario"], [reader.owner])
        run["replacement"] = replacement.name
        event(run, "Router", f"Next choice: {replacement.name}. {ranking}")


def challenge(run):
    if run["scenario"] == "Impersonation":
        if not network.authenticated(network.rogue, network.quill.name):
            adjust(run, network.rogue, -10, "Claim to be Quill rejected. Quill unaffected")
    elif run["scenario"] == "Fake reviews":
        for fan in network.fans:
            if not network.feedback_allowed(fan, network.rogue, None):
                event(run, fan.name, "Review for Mimic rejected · no verified assignment", "bad")
        score = run["scores"]["Mimic"]
        event(run, "Registry", f"Mimic trust {network.rogue.initial} → {score} · no credit")


def execute(key, recovery=False):
    team = [network.atlas] if recovery else []
    try:
        for index in range(len(team), 3):
            with transaction() as db:
                run = read(db, key)
                if run["status"] != "Running":
                    return
                if index == 0:
                    challenge(run)
                agent, why = network.discover(index, run["scores"], run["scenario"],
                                              [member.owner for member in team])
                team.append(agent)
                run["team"].append(agent.name)
                event(run, "Router", f"Selected {agent.name}. {why}")
                save(db, run)
            time.sleep(delay)
            # Release the database during inference so Stop can win the commit race.
            with transaction() as db:
                if read(db, key)["status"] != "Running":
                    return
            if index == 0:
                result = network.retrieve(run["ticket"], run["window"])
            elif index == 1:
                result = network.draft(run, agent)
            with transaction() as db:
                run = read(db, key)
                if run["status"] != "Running":
                    return
                if not network.authenticated(agent, run["team"][index]):
                    raise ValueError("Untrusted result")
                if index == 0:
                    run["evidence"] = result
                    event(run, agent.name, f"Matched {result['code']} by text similarity")
                elif index == 1:
                    run["draft"] = result
                    event(run, agent.name, result["text"])
                else:
                    finish(run, team)
                save(db, run)
    except Exception as error:
        with transaction() as db:
            run = read(db, key)
            if run["status"] == "Running":
                run["status"] = "Failed"
                event(run, "Host", f"{type(error).__name__} · check local model and configuration", "bad")
                save(db, run)


@app.get("/")
def home():
    return FileResponse(root / "index.html")


@app.get("/api")
def overview():
    with transaction() as db:
        rows = db.execute("SELECT data FROM runs ORDER BY rowid DESC LIMIT 20").fetchall()
    return dict(model=network.model or "Local ML", agents=network.profiles(
        {a.name: a.initial for a in network.registry}), history=[json.loads(row[0]) for row in rows])


@app.get("/api/{key}")
def state(key: str):
    with transaction() as db:
        return read(db, key)


@app.post("/api")
def start(request: Request, tasks: BackgroundTasks):
    data = request.model_dump()
    if request.scenario == "Bad work":
        data["days"] = request.window + 12
    run = dict(**data, id=uuid.uuid4().hex, status="Running", events=[], team=[],
               scores={a.name: a.initial for a in network.registry},
               ticket=f"I received my purchase {data['days']} days ago. Can I return it for a refund?")
    event(run, "Host", f"{request.scenario} · isolated test registry")
    with transaction() as db:
        save(db, run)
    tasks.add_task(execute, run["id"])
    return run


@app.post("/api/{key}/recover")
def recover(key: str, tasks: BackgroundTasks):
    with transaction() as db:
        run = read(db, key)
        if run["status"] != "Blocked" or "rejected" in run:
            raise HTTPException(409, "Recovery unavailable")
        run["rejected"] = run.pop("draft")
        run.pop("reason")
        run["team"] = run["team"][:1]
        run["status"] = "Running"
        event(run, "Router", "Reusing verified policy and ranking writers again")
        save(db, run)
    tasks.add_task(execute, key, True)
    return run


@app.post("/api/{key}/{action}")
def control(key: str, action: Literal["stop", "approve"]):
    with transaction() as db:
        run = read(db, key)
        allowed = ["Awaiting approval"] if action == "approve" else ["Running", "Awaiting approval"]
        if run["status"] not in allowed:
            raise HTTPException(409, "Run already closed or approval unavailable")
        run["status"] = "Approved" if action == "approve" else "Stopped"
        event(run, "Operator", run["status"] + " · local only")
        save(db, run)
        return run

