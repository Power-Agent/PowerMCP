from __future__ import annotations

import os
import psutil
import logging
from typing import Optional, TYPE_CHECKING
from pscad_mcp.core.executor import robust_executor

if TYPE_CHECKING:
    import mhi.pscad

logger = logging.getLogger("pscad-mcp.connection")

class PSCADConnectionManager:
    """
    Singleton Manager for PSCAD lifecycle and connection health.
    """
    _instance: Optional['PSCADConnectionManager'] = None
    _pscad: Optional[mhi.pscad.PSCAD] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(PSCADConnectionManager, cls).__new__(cls)
        return cls._instance

    @property
    def pscad(self) -> mhi.pscad.PSCAD:
        """Get a safe, verified PSCAD instance."""
        if self._pscad is None:
            raise RuntimeError("PSCAD not connected. Use get_local_pscad or launch_pscad first.")
        
        # OS-level check
        if not self.is_process_running():
            self._pscad = None
            raise RuntimeError("PSCAD process (PSCAD.exe) is not running on the system.")
            
        # Heartbeat check
        try:
            if not self._pscad.is_alive():
                self._pscad = None
                raise RuntimeError("Connection to PSCAD lost.")
            self._pscad.is_busy() # RMI check
        except Exception as e:
            self._pscad = None
            raise RuntimeError(f"PSCAD is unresponsive: {str(e)}")
            
        return self._pscad

    def is_process_running(self) -> bool:
        """Check if PSCAD.exe is in the system process table."""
        for proc in psutil.process_iter(['name']):
            if proc.info['name'] and 'pscad' in proc.info['name'].lower():
                return True
        return False

    # True when this server launched the PSCAD instance it is connected to,
    # False when it attached to one that was already running (usually the
    # user's own session). quit_pscad uses it to avoid closing the latter.
    launched_by_mcp: bool = False
    # Server address of the instance this server launched, kept across
    # disconnect() so repair_connection reconnects to it instead of starting
    # a second PSCAD (and holding a second license).
    _launched_address: Optional[tuple] = None

    @staticmethod
    def _env_flag(name: str, default: bool) -> bool:
        value = os.environ.get(name)
        if value is None or not value.strip():
            return default
        return value.strip().lower() in ("1", "true", "yes", "on")

    @staticmethod
    def _scratch_workspace_path() -> Optional[str]:
        roots = os.environ.get("POWERIO_MCP_ALLOWED_ROOTS", "")
        first = next((r.strip() for r in roots.split(os.pathsep) if r.strip()), None)
        return os.path.join(first, "pscad_mcp_workspace.pswx") if first else None

    async def attach_local(self) -> str:
        """Connect to PSCAD, launching a dedicated instance by default.

        Environment variables:
          PSCAD_VERSION              version to launch (e.g. "5.0.2"). Without
                                     it mhi.pscad picks one, which can differ
                                     between calls when several are installed.
          PSCAD_X64                  "1" (default) for the 64-bit build.
          PSCAD_MCP_ATTACH_EXISTING  "1" to attach to a PSCAD that is already
                                     running (the previous default) instead of
                                     launching one.
          PSCAD_MCP_CLEAN_WORKSPACE  "1" (default): in a launched instance,
                                     replace the workspace PSCAD reopens from
                                     the user profile with an empty one, so
                                     the agent does not see the user's
                                     projects.
        A live connection is reused.
        """
        if self._pscad is not None:
            try:
                if self._pscad.is_alive():
                    how = "launched by this server" if self.launched_by_mcp else "attached"
                    return f"Already connected to PSCAD {self._pscad.version} ({how})."
            except Exception:
                pass
            self._pscad = None
            self.launched_by_mcp = False

        # PSCAD's generated EMTDC run batch launches the compiled solver by a
        # bare name from the build directory (``pushd <dir>`` then
        # ``<project>.exe``). If ``NoDefaultCurrentDirectoryInExePath`` is set in
        # our environment (some launchers set it), PSCAD inherits it and Windows
        # refuses to find the exe in the current directory -- the run dies
        # immediately with "'<project>.exe' is not recognized as an internal or
        # external command". Scrub it so the PSCAD instance we launch, and the
        # EMTDC processes it spawns, can run normally.
        os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
        try:
            import mhi.pscad
        except ImportError as e:
            raise RuntimeError(
                "PSCAD support requires Windows, a PSCAD installation, and "
                "`pip install powermcp[pscad-windows]` (provides mhi-pscad/mhi-psout). "
                "Original import error: " + repr(e)
            )

        if self._launched_address:
            host, port = self._launched_address
            try:
                self._pscad = await robust_executor.run_safe(mhi.pscad.connect, host, port, _timeout=30)
                self.launched_by_mcp = True
                return f"Reconnected to the PSCAD {self._pscad.version} instance launched by this server."
            except Exception as e:
                logger.info("Could not reconnect to the launched PSCAD at %s:%s (%s).", host, port, e)
                self._launched_address = None

        if self._env_flag("PSCAD_MCP_ATTACH_EXISTING", False):
            return await self._attach_existing_or_launch(mhi.pscad)
        return await self._launch_dedicated(mhi.pscad)

    async def _launch_dedicated(self, pscad_module) -> str:
        version = os.environ.get("PSCAD_VERSION", "").strip() or None
        x64 = self._env_flag("PSCAD_X64", True)
        try:
            # Cold-launching PSCAD can take well over the default 30 s watchdog.
            self._pscad = await robust_executor.run_safe(
                pscad_module.launch, version=version, x64=x64, silence=True, _timeout=180
            )
        except Exception as e:
            logger.error(f"Launch failed: {e}")
            raise RuntimeError(f"Failed to launch PSCAD {version or '(any version)'}: {e}")
        self._remember_launched()

        note = ""
        if self._env_flag("PSCAD_MCP_CLEAN_WORKSPACE", True):
            try:
                previous = await robust_executor.run_safe(lambda: self._pscad.workspace_name)
                path = self._scratch_workspace_path()
                if path:
                    await robust_executor.run_safe(self._pscad.new_workspace, path)
                else:
                    await robust_executor.run_safe(self._pscad.new_workspace)
                note = f" Started with an empty workspace (the profile workspace '{previous}' was not kept)."
            except Exception as e:
                note = f" WARNING: could not replace the profile workspace ({e}); its projects are loaded."
        return f"Launched a dedicated PSCAD {self._pscad.version} instance.{note}"

    async def _attach_existing_or_launch(self, pscad_module) -> str:
        """Attach to a running PSCAD, or launch one if none accepts."""
        try:
            # Cold-launching PSCAD can take well over the default 30 s watchdog;
            # give the attach/launch a generous timeout.
            try:
                self._pscad = await robust_executor.run_safe(pscad_module.application, _timeout=120)
                self.launched_by_mcp = False
            except Exception as attach_err:
                # application() only catches ConnectionRefusedError before
                # launching; a stale PSCAD process with no automation listener
                # raises ProcessLookupError instead, so it never falls back to
                # launching. Start a fresh instance explicitly in that case.
                logger.info("Could not attach to a running PSCAD (%s); launching a new instance.", attach_err)
                self._pscad = await robust_executor.run_safe(pscad_module.launch, _timeout=180)
                self._remember_launched()
            return f"Successfully attached to PSCAD {self._pscad.version} (Local)."
        except Exception as e:
            logger.error(f"Attach failed: {str(e)}")
            raise RuntimeError(f"Failed to attach to PSCAD: {str(e)}")

    def _remember_launched(self) -> None:
        self.launched_by_mcp = True
        try:
            # server_address() is a method in mhi-pscad 3.x.
            address = self._pscad.server_address
            self._launched_address = tuple(address() if callable(address) else address)[:2]
        except Exception:
            self._launched_address = None

    def disconnect(self):
        """Reset the internal handle (the launched instance's address is kept)."""
        self._pscad = None
        self.launched_by_mcp = False

    def forget_launched_instance(self):
        """Drop the handle and the address of a launched instance that was closed."""
        self.disconnect()
        self._launched_address = None

# Global singleton
pscad_manager = PSCADConnectionManager()
