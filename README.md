# Relay | Dumroo PS 2

A local network of support agents reviews synthetic refund requests. Watch demo.mp4 and read submission.pdf for the results and AI log.

## Launch on Windows

Use Python 3.13. From the extracted project folder run these PowerShell commands.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8741
```

Open http://127.0.0.1:8741 and use one server worker. On macOS or Linux use python3 and .venv/bin/python. The default model runs offline after installation. Stop the server with Ctrl+C. The application creates runs.sqlite locally.

## Judge walkthrough

1. Select **Bad work** and **Run scenario**. Mimic is available for this test and outranks Quill. Day 42 exceeds the 30-day policy. Iris blocks the promise. Click **Retry with next writer** to reuse Atlas's evidence and rank the candidates again. Quill should decline the refund. Approve locally.
2. Run **Impersonation**. The registry rejects Mimic's claim to be Quill. Inspect the log, then approve the valid team's work.
3. Run **Fake reviews**. Scroll down in the log to see all three rejected reviews. Approve the valid draft.
4. In **Standard** try day 31 with windows of 30 then 31. Approve between runs. The recommendation should change. Run again and press **Stop** while the writer works. Check the history after five seconds.
5. Click any agent to inspect its profile. The diamond is the trust score. The activity log shows newest events first. Each run has isolated scores. Recovery keeps the scores within that run.

## Repeatable tests

In a second terminal use these commands. Each uses a temporary SQLite database.

```powershell
.venv\Scripts\python checks.py impersonation
.venv\Scripts\python checks.py reviews
.venv\Scripts\python checks.py badwork
.venv\Scripts\python checks.py
```

The last command includes boundary dates, recovery, duplicate approval, replayed feedback and a late result arriving after cancellation.

## Code and limits

- agents.py contains the registry, eligibility filters, TF-IDF retrieval, local logistic classifier and deterministic review. The default model learns a simple date boundary from generated labels. The reply is templated from its binary decision. Only the refund scenario is supported.
- app.py runs the host, uses SQLite transactions for state changes and stores event history. Stop blocks subsequent commits. In-flight inference can finish locally. An abrupt server exit can leave a running record. Use Stop in history and start a fresh run.
- index.html is the dashboard. GET /docs exposes the API schema. Only use the loopback server with test data. The operator is trusted. Agent identity uses private in-process object references. Running arbitrary external agent code would require a separate authenticated transport and isolation.
- Optional local Ollama integration replaces the classifier for ordinary writers. Set OLLAMA_MODEL to an installed model name in the server environment before startup with Ollama on 127.0.0.1:11434. It must answer ELIGIBLE or INELIGIBLE. Remove the variable for deterministic judging. The optional model path has not been tested with a live model.
