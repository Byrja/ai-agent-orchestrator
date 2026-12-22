# AI Agent Orchestrator

**The button is visible. Does it work?** The same input produces two different decisions depending on what the human actually asked us to verify.

```mermaid
flowchart LR
  A[Human brief] --> B{Scope}
  B -->|visibility or interaction| C[Menu · buttons only]
  B -->|interaction only| D[Flow · handlers only]
  C --> E{Evidence agrees?}
  D --> E
  E -->|all pass| F[Human review]
  E -->|anything else| G[Hold]
```

## Reproduce the decision

Python 3.10+ · standard library · no accounts needed. Run from this directory.

```sh
python3 router.py visibility           # HUMAN REVIEW — menu only
python3 router.py interaction          # HOLD — intentional exit 1
python3 router.py interaction --fixed  # HUMAN REVIEW — handler registered
python3 -m unittest -v
```

The second command should print:

```text
menu / fixture / attempts=1 / PASS
flow / fixture / attempts=1 / BLOCK
interaction: HOLD
```

The [original product change](https://github.com/Byrja/ai-development-playbook/blob/main/case.md) inspired this exercise. The missing handler is deliberately synthetic. Registration alone cannot prove that a tap changes session state. That needs a separate integration test.

## What the router owns

- **Scope.** The caller chooses the claim. Each [skill](router.py) declares one question and one evidence field. The model never chooses its own permissions.
- **Isolation.** Two roles run concurrently for interaction checks. Each gets the action and its own list, not the full project. A timeout retries only that role once. Errors and malformed verdicts stop the handoff.
- **Disagreement.** A model can veto a change but cannot override missing evidence. The deterministic check is intentionally simple: for this tiny task, it is cheaper and more reliable than an LLM.
- **Review.** Nothing here writes code or deploys. [See the next gate](https://github.com/Byrja/ai-development-playbook) for what happens if a patch changes after approval.

## What survives a restart?

Use a fresh demo database. Run these separately:

```sh
python3 router.py interaction --fixed --history demo.db
python3 router.py interaction --history demo.db
```

The second run recalls `HUMAN REVIEW` but returns `HOLD`. SQLite keeps only the last decision per action and scope. No prompt, response or approval is reused.

## Optional local inference

`python3 router.py interaction --local MENU_MODEL FLOW_MODEL` uses the named models on a local OpenAI-compatible server at `127.0.0.1:11434/v1/chat/completions`. Replace both names with installed IDs. The server must echo the exact model ID and return `finish_reason: stop`. No automatic model substitution. Timeout is 30 seconds per socket operation, not a total deadline.

The default uses deterministic functions, not simulated model transcripts. [Tests](test_router.py) use a mock HTTP boundary, not a quality evaluation of any model.

## Attribution

I use Hermes Agent as a framework for AI-assisted development. This standalone, AI-assisted reconstruction illustrates my decisions about scope, evidence and human approval. It does not import Hermes, production prompts, or private conversations.
