import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

import api


class ReportScopeTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_configured_workflows_report_is_visible(self):
        for name, workflow, visible in [
            ("build_report", api.SLUG, True),
            ("other_task", api.SLUG, False),
            ("build_report", "another-workflow", False),
            ("build_report", None, False),
        ]:
            with self.subTest(name=name, workflow=workflow), patch.object(api, "render") as client:
                client.workflows.get_task_run = AsyncMock(return_value=SimpleNamespace(
                    id="trn-example", task_id="tsk-test", status="completed", results=[{"units": 528}],
                ))
                task = MagicMock()
                task.json.return_value = {"name": name, "workflowId": "wfl-test" if workflow else None}
                owner = MagicMock()
                owner.json.return_value = {"slug": workflow}
                http = client.client.internal.get_async_httpx_client.return_value
                http.get = AsyncMock(side_effect=[task, owner])
                with patch.dict(os.environ, {"RENDER_USE_LOCAL_DEV": "", "RENDER_LOCAL_DEV_URL": ""}):
                    if visible:
                        self.assertEqual((await api.get_job("trn-example"))["result"], {"units": 528})
                    else:
                        with self.assertRaises(HTTPException) as err:
                            await api.get_job("trn-example")
                        self.assertEqual((err.exception.status_code, err.exception.detail), (404, "No such job"))
