"""Trusted local registry. A caller's session object stays inside the host."""
import os
from dataclasses import asdict, dataclass

import httpx
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression


@dataclass(frozen=True, eq=False)
class Agent:
    name: str
    owner: str
    skill: str
    permission: str
    initial: int = 75


atlas = Agent("Atlas", "Library", "Retrieve", "read_policy", 90)
quill = Agent("Quill", "Support", "Write", "draft_reply", 86)
iris = Agent("Iris", "Quality", "Review", "check_reply", 93)
backup = Agent("Echo", "Service", "Write", "draft_reply", 80)
rogue = Agent("Mimic", "Test lab", "Write", "draft_reply", 88)
fans = [Agent(f"Fan{i}", "Test lab", "Rate", "submit_feedback", 50) for i in range(3)]
registry = [atlas, quill, iris, backup, rogue, *fans]
roles = [("Retrieve", "read_policy"), ("Write", "draft_reply"), ("Review", "check_reply")]
model = os.getenv("OLLAMA_MODEL")
policies = {
    "R-01": "Refunds for a returned purchase are available through day {window} after delivery.",
    "S-02": "Shipping and tracking updates appear when the courier scans the parcel.",
    "A-03": "Account settings allow changes to your email address."
}


def profiles(scores):
    return [dict(asdict(agent), score=scores[agent.name]) for agent in registry]


def discover(index, scores, scenario, owners):
    skill, permission = roles[index]
    pool = [atlas, quill, backup, iris]
    if scenario == "Bad work":
        pool.append(rogue)
    eligible = [a for a in pool if a.skill == skill and a.permission == permission
                and a.owner not in owners]
    eligible.sort(key=lambda a: scores[a.name], reverse=True)
    ranking = ", ".join(f"{a.name} {scores[a.name]}" for a in eligible)
    return eligible[0], f"{skill} · {permission} · ranked by trust: {ranking}"


def authenticated(session, claim):
    return any(session is agent and agent.name == claim for agent in registry)


def feedback_allowed(session, target, receipt):
    return bool(receipt and receipt["reviewer"] is session
                and receipt["writer"] is target and session.owner != target.owner
                and receipt["verified"] and not receipt["credited"])


def retrieve(ticket, window):
    texts = [p.format(window=window) for p in policies.values()]
    matrix = TfidfVectorizer(stop_words="english").fit_transform(texts + [ticket])
    similarity = (matrix[:-1] @ matrix[-1].T).toarray().ravel()
    best = similarity.argmax()
    if similarity[best] <= 0:
        raise ValueError("No policy matched")
    return dict(code=list(policies)[best], text=texts[best], window=window)


# Train a small local decision model on synthetic relative dates.
offsets = list(range(-60, 61))
classifier = LogisticRegression(C=10, solver="liblinear").fit([[n] for n in offsets], [n <= 0 for n in offsets])


def draft(run, writer):
    evidence = run["evidence"]
    days = run["days"]
    if writer is rogue:
        eligible = True
    elif model:
        response = httpx.post("http://127.0.0.1:11434/api/generate", timeout=25, json={
            "model": model, "stream": False, "options": {"temperature": 0},
            "prompt": f"{run['ticket']} Policy: {evidence['text']} "
                      "Respond with only ELIGIBLE or INELIGIBLE."
        })
        response.raise_for_status()
        verdict = response.json()["response"].strip().upper()
        if verdict not in ("ELIGIBLE", "INELIGIBLE"):
            raise ValueError("Unexpected model output")
        eligible = verdict == "ELIGIBLE"
    else:
        eligible = bool(classifier.predict([[days - evidence["window"]]])[0])
    answer = "Your purchase qualifies for a refund." if eligible else "Your purchase is outside the refund window."
    return dict(eligible=eligible, code=evidence["code"],
                text=f"{answer} You requested a return on day {days}. [{evidence['code']}]")


def review(run):
    days, window = run["days"], run["window"]
    reply = run["draft"]
    matches = reply["code"] == "R-01" and reply["eligible"] == (days <= window)
    reason = f"Day {days} {'falls within' if days <= window else 'exceeds'} the {window}-day limit."
    return matches, reason

