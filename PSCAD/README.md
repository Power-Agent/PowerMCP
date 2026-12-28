# PSCAD Enterprise MCP Server

A professional, robust Model Context Protocol (MCP) server for **Power System Computer Aided Design (PSCAD)**. This server enables AI assistants (like Claude and Gemini) to automate PSCAD simulations, manage projects, and analyze results directly on a local Windows machine.

## 🚀 Key Features

- **Local-First Approach**: Launches a dedicated local PSCAD instance through `mhi.pscad.launch()` (or attaches to a running one if configured).
- **Source-Enriched Documentation**: Uses AST (Abstract Syntax Tree) analysis to extract decorators (like `@rmi` and `@requires`) and type hints directly from the `mhi-pscad` library, providing the AI with deep API awareness.
- **Execution Watchdog**: A 30-second timeout layer prevents AI tools from hanging if PSCAD is frozen or showing a modal dialog.
- **Process Monitoring**: OS-level detection of `PSCAD.exe` crashes or closures.
- **Thread-Safe Command Queue**: Ensures sequential execution, critical for PSCAD's single-threaded COM/RMI interface.

---

## 🛠 Installation

### 1. Prerequisites
- **Windows OS**: Required for local PSCAD automation (RMI).
- **PSCAD Installed**: Ensure PSCAD and its Python libraries are available on your system.
- **Python 3.11+**: Recommended for best compatibility.

### 2. Automated Setup
The easiest way to get started is by running the automated installer:

```bash
# Clone the repository
git clone https://github.com/LL0pez20/pscad-mcp.git
cd pscad-mcp

# Run the installer
python mcp_installer.py
```

The installer will:
- Install the `pscad-mcp` package and all dependencies.
- Synchronize your local PSCAD API documentation (Markdown + Raw).
- Generate the exact configuration commands for your AI tools.

---

## 🤖 AI Tool Integration

Once the server is installed, you can add it to your favorite AI assistant using the following commands:

### Gemini CLI
Connect the PSCAD MCP server to your Gemini CLI:
```bash
gemini mcp add pscad-mcp python pscad_mcp/main.py
```

### Claude Code
If you are using Anthropic's **Claude Code** (the agentic CLI), add it with:
```bash
claude mcp add pscad-mcp python pscad_mcp/main.py
```

### Claude Desktop
For the **Claude Desktop** app, add the following to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "pscad": {
      "command": "python",
      "args": ["/path/to/pscad-mcp/pscad_mcp/main.py"]
    }
  }
}
```
*Note: The `mcp_installer.py` will print the absolute path for you.*

### PSCAD instance settings
Optional environment variables for the server process:

| Variable | Default | Effect |
|---|---|---|
| `PSCAD_VERSION` | unset | PSCAD version to launch, e.g. `5.0.2`. Unset, `mhi.pscad` picks one, which can change between sessions when several versions are installed. |
| `PSCAD_X64` | `1` | Launch the 64-bit build. |
| `PSCAD_MCP_ATTACH_EXISTING` | `0` | `1` attaches to a PSCAD that is already running (for example the user's own session) instead of launching a dedicated instance. |
| `PSCAD_MCP_CLEAN_WORKSPACE` | `1` | In a launched instance, replace the workspace PSCAD reopens from the user profile with an empty, unsaved one, so the agent does not see the user's other projects. If PSCAD refuses, `get_local_pscad` returns a warning and the profile workspace stays loaded. |

A dedicated instance needs its own PSCAD license seat. If the only seat is held
by a PSCAD that is already open, the new instance starts unlicensed: close the
other one, or set `PSCAD_MCP_ATTACH_EXISTING=1` to work in it.

---

## 🏗 Implementation Details

### Architecture (SOLID Principles)
The server is built using a modular package structure to ensure maintainability and testability:
- **`core/connection_manager.py`**: A **Singleton** that manages the lifecycle of the PSCAD instance and monitors OS-level process health.
- **`core/executor.py`**: Implements the **Command/Proxy Pattern**. All calls to PSCAD are proxied through a single-worker thread pool with an `asyncio` watchdog.
- **`tools/`**: Modularized toolsets (App, Project, Data, SimSet) following the **Single Responsibility Principle**.

### Safety Mechanisms
1. **JSON-RPC Compliance**: The server enforces strict JSON serializability of all return types and prevents `stdout` pollution.
2. **Heartbeat Checks**: Before every command, the server performs a "heartbeat" check (`is_busy()`) to ensure the connection is still valid.
3. **Parameter Validation**: `validate_component_parameters` checks each value against the parameter's form definition (integer range, choices, real min/max in the parameter's units), and `set_component_parameters` refuses invalid values unless `force=True`.

---

## 📖 Available Tools

### System & Lifecycle
- `get_local_pscad`: Launch a dedicated local PSCAD instance, or attach to a running one with `PSCAD_MCP_ATTACH_EXISTING=1`.
- `get_pscad_status`: Health check and version info.
- `sync_documentation`: Extract and update AI's internal reference files (20 modules covered).
- `list_documentation`: List available PSCAD API documentation modules.
- `read_documentation`: Read clean, LLM-optimized Markdown documentation for a specific module.
- `repair_connection`: Force-reset the RMI connection (reconnects to the instance the server launched).
- `quit_pscad`: Close the PSCAD instance the server launched; an attached instance is only closed with `force=True`.

### Project & Components
- `load_projects`: Load `.pscx`, `.pslx`, or `.pswx` files.
- `list_projects`: Get a list of loaded cases/libraries.
- `run_project`: Start a simulation (includes license verification).
- `get_run_status`: Monitor simulation progress.
- `find_components`: Locate components by definition (`master:pgb`, `<project>:<definition>`, or a bare definition name) and/or Name; returns the `id` used by the parameter tools.
- `get_component_parameters`: Retrieve all parameter values for a component.
- `set_component_parameters`: Update multiple parameters at once (validated first; `force=True` skips the check).
- `validate_component_parameters`: Check proposed values against each parameter's legal range or choices, without changing anything.
- `get_project_settings`: Retrieve project runtime settings.
- `set_project_settings`: Update project runtime settings (Duration, TimeStep, etc.).

### Simulation Sets (Batch)
Simulation sets belong to the workspace, not to a project.
- `list_simulation_sets`: List the workspace's simulation sets and their tasks.
- `create_simulation_set`: Create an empty simulation set.
- `add_task_to_set`: Add a loaded case project as a task of a simulation set.
- `run_simulation_set`: Build and run every task of a set; blocks until the set finishes or `timeout_seconds` (default 3600, `0` = no limit) elapses. A timeout does not cancel the set.

### Data & Results
- `get_project_output`: Capture simulation runtime messages.
- `read_output_file`: Parse `.psout` or `.out` results into JSON.

---

## 🧪 Testing & Validation
Run the full test suite to verify logic, protocol integrity, and tool behavior:
```bash
# Run all tests
python -m unittest discover tests

# Run enhanced tool tests specifically
python -m unittest tests/test_enhanced_tools.py
```
*Note: Unit tests use mocks to simulate PSCAD behavior, allowing verification on any OS.*
