"""Route one candidate. No agent can merge or deploy it."""

import argparse
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPConnection


@dataclass(frozen=True)
class Skill:
    role: str
    question: str
    field: str


MENU = Skill("menu", "Does the menu expose this action?", "buttons")
FLOW = Skill("flow", "Does tapping it reach a handler?", "handlers")
ROUTES = {"visibility": (MENU,), "interaction": (MENU, FLOW)}


def offline(model, skill, packet):
    return "PASS" if packet["action"] in packet[skill.field] else "BLOCK"


def local_model(model, skill, packet):
    prompt = (
        f"{skill.question} Check whether action is an exact member of "
        f"{skill.field}. Return only PASS or BLOCK. Data: {json.dumps(packet)}"
    )
    body = json.dumps(
        {
            "model": model,
            "temperature": 0,
            "max_tokens": 16,
            "messages": [{"role": "user", "content": prompt}],
        }
    )
    conn = HTTPConnection("127.0.0.1", 11434, timeout=30)
    try:
        conn.request(
            "POST", "/v1/chat/completions", body, {"Content-Type": "application/json"}
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("provider error")
        data = json.loads(response.read(65536))
        choice = data["choices"][0]
        if data["model"] != model or choice["finish_reason"] != "stop":
            raise ValueError("unexpected model or incomplete output")
        return choice["message"]["content"].strip()
    finally:
        conn.close()


def check(skill, model, packet, ask):
    expected = offline(model, skill, packet)
    for attempt in (1, 2):
        try:
            verdict = ask(model, skill, packet)
        except TimeoutError:
            if attempt == 1:
                continue
            verdict = "TIMEOUT"
        except Exception:
            verdict = "ERROR"
        else:
            if verdict not in ("PASS", "BLOCK"):
                verdict = "INVALID"
            elif verdict == "PASS" and expected != "PASS":
                verdict = "CONFLICT"
        return skill.role, model, attempt, verdict


def route(intent, action, candidate, models, ask=offline):
    skills = ROUTES[intent]
    if not isinstance(action, str) or not action.strip():
        raise ValueError("missing action")
    jobs = []
    for skill in skills:
        model, items = models[skill.role], candidate[skill.field]
        if not isinstance(model, str) or not model.strip():
            raise ValueError("missing model")
        if not isinstance(items, list) or not all(isinstance(s, str) for s in items):
            raise ValueError("invalid evidence")
        jobs.append((skill, model, {"action": action, skill.field: tuple(items)}, ask))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(check, *job) for job in jobs]
        results = [f.result() for f in futures]
    ready = all(row[-1] == "PASS" for row in results)
    return results, "HUMAN REVIEW" if ready else "HOLD"


def remember(path, action, intent, decision):
    # History explains a change; it never replaces a fresh check.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS history "
            "(action TEXT, intent TEXT, decision TEXT, PRIMARY KEY(action, intent))"
        )
        previous = db.execute(
            "SELECT decision FROM history WHERE action=? AND intent=?", (action, intent)
        ).fetchone()
        db.execute(
            "INSERT OR REPLACE INTO history VALUES (?, ?, ?)",
            (action, intent, decision),
        )
        return previous[0] if previous else "NEW"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("intent", choices=ROUTES)
    parser.add_argument("--fixed", action="store_true")
    parser.add_argument("--history", metavar="DEMO_DB")
    parser.add_argument("--local", nargs=2, metavar=("MENU_MODEL", "FLOW_MODEL"))
    args = parser.parse_args()
    action = "act:reroll"
    candidate = {"buttons": [action, "exit"], "handlers": ["exit"]}
    if args.fixed:
        candidate["handlers"].append(action)
    models = dict(zip(("menu", "flow"), args.local or ("fixture", "fixture")))
    rows, decision = route(
        args.intent, action, candidate, models, local_model if args.local else offline
    )
    for role, name, attempts, status in rows:
        print(f"{role} / {name} / attempts={attempts} / {status}")
    if args.history:
        print("Previous:", remember(args.history, action, args.intent, decision))
    print(f"{args.intent}: {decision}")
    raise SystemExit(int(decision == "HOLD"))
