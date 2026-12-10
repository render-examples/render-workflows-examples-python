import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from render.workflows._models.step import StepStartResponse
from render.workflows._models.task import InputResponse
from render.workflows.durable_context import DurableFlowContext

from issue_flow import summarize_issue

ARGS = ("acme/storefront", 42, "opened")


class FixtureJournal:
    def __init__(self, path):
        self.path = path

    def step_start(self, request):
        self.started = request.to_dict()
        return StepStartResponse(applied=True)

    def step_complete(self, request):
        outcome = request.to_dict()["outcome"]
        self.path.write_text(json.dumps({
            **self.started, "type": "inline", "workflow_attempt": 0,
            "completed_at": outcome["completed_at"], "output": outcome["output"]["data"],
        }))
        os._exit(75)  # Simulate losing the worker after the checkpoint was saved.


def attempt(journal, steps, attempt_number):
    inputs = InputResponse.from_dict({
        "task_name": summarize_issue.name, "task_run_id": "fixture",
        "attempt": attempt_number, "history": {"steps": steps},
    })
    with DurableFlowContext(journal, inputs) as ctx:
        return asyncio.run(summarize_issue.func(ctx, *ARGS))


class ReplayTest(unittest.TestCase):
    def test_reuses_processing_time(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "step.json"
            first = subprocess.run([sys.executable, "-m", "tests.test_issue_flow", str(checkpoint)])
            self.assertEqual(first.returncode, 75)
            step = json.loads(checkpoint.read_text())
        processed_at = json.loads(base64.b64decode(step["output"]))
        # A replay of this completed step must make no calls to the journal.
        self.assertEqual(attempt(None, [step], 1), {
            "summary": "acme/storefront#42 opened", "processed_at": processed_at,
        })


if __name__ == "__main__":
    attempt(FixtureJournal(Path(sys.argv[1])), [], 0)
