"""Connection lifecycle: dedicated instance, reconnection and the quit guard.

mhi.pscad is replaced by a fake module so the suite runs without PSCAD.
"""
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from pscad_mcp.core.connection_manager import pscad_manager
from pscad_mcp.tools.app_tools import quit_pscad, repair_connection


def fake_instance(version="5.0.2", address=("127.0.0.1", 54321)):
    pscad = MagicMock()
    pscad.version = version
    pscad.is_alive.return_value = True
    pscad.server_address.return_value = address  # a method in mhi-pscad 3.x
    pscad.workspace_name = "ClientWorkspace"
    return pscad


class ConnectionTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        pscad_manager.forget_launched_instance()
        self.module = types.ModuleType("mhi.pscad")
        self.module.launch = MagicMock(side_effect=lambda **kw: fake_instance())
        self.module.application = MagicMock(side_effect=lambda: fake_instance())
        self.module.connect = MagicMock(side_effect=lambda host, port: fake_instance())
        mhi = types.ModuleType("mhi")
        mhi.pscad = self.module
        modules = patch.dict(sys.modules, {"mhi": mhi, "mhi.pscad": self.module})
        modules.start()
        self.addCleanup(modules.stop)
        running = patch.object(type(pscad_manager), "is_process_running", return_value=True)
        running.start()
        self.addCleanup(running.stop)
        self.addCleanup(pscad_manager.forget_launched_instance)

    def env(self, **values):
        cleared = {k: "" for k in ("PSCAD_VERSION", "PSCAD_X64", "PSCAD_MCP_ATTACH_EXISTING",
                                    "PSCAD_MCP_CLEAN_WORKSPACE", "POWERIO_MCP_ALLOWED_ROOTS")}
        cleared.update(values)
        return patch.dict(os.environ, cleared)

    async def test_launches_pinned_version_with_an_empty_workspace(self):
        root = os.path.abspath("scratch-root")
        with self.env(PSCAD_VERSION="5.0.2", POWERIO_MCP_ALLOWED_ROOTS=root):
            message = await pscad_manager.attach_local()

        self.module.launch.assert_called_once_with(version="5.0.2", x64=True, silence=True)
        self.module.application.assert_not_called()
        pscad_manager._pscad.new_workspace.assert_called_once_with(
            os.path.join(root, "pscad_mcp_workspace.pswx"))
        self.assertTrue(pscad_manager.launched_by_mcp)
        self.assertIn("ClientWorkspace", message)

    async def test_clean_workspace_can_be_disabled(self):
        with self.env(PSCAD_MCP_CLEAN_WORKSPACE="0"):
            await pscad_manager.attach_local()
        pscad_manager._pscad.new_workspace.assert_not_called()

    async def test_reuses_a_live_connection(self):
        with self.env():
            await pscad_manager.attach_local()
            message = await pscad_manager.attach_local()
        self.assertEqual(self.module.launch.call_count, 1)
        self.assertIn("Already connected", message)

    async def test_repair_reconnects_to_the_launched_instance(self):
        with self.env():
            await pscad_manager.attach_local()
            message = await repair_connection()
        self.assertEqual(self.module.launch.call_count, 1)
        self.module.connect.assert_called_once_with("127.0.0.1", 54321)
        self.assertTrue(pscad_manager.launched_by_mcp)
        self.assertIn("Reconnected", message)

    async def test_attach_existing_is_opt_in_and_quit_refuses_it(self):
        with self.env(PSCAD_MCP_ATTACH_EXISTING="1"):
            await pscad_manager.attach_local()
        self.module.application.assert_called_once()
        self.module.launch.assert_not_called()
        self.assertFalse(pscad_manager.launched_by_mcp)

        attached = pscad_manager._pscad
        message = await quit_pscad()
        attached.quit.assert_not_called()
        self.assertIn("Not closed", message)

        await quit_pscad(force=True)
        attached.quit.assert_called_once()

    async def test_quit_closes_the_launched_instance(self):
        with self.env():
            await pscad_manager.attach_local()
        launched = pscad_manager._pscad
        self.assertEqual(await quit_pscad(), "PSCAD terminated.")
        launched.quit.assert_called_once()
        self.assertIsNone(pscad_manager._launched_address)


if __name__ == "__main__":
    unittest.main()
