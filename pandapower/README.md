# Pandapower MCP Server

MCP server for pandapower transmission system analysis, enabling network creation, power flow, and contingency analysis.

## Requirements

- Python 3.11 or higher
- [pandapower](https://github.com/e2nIEE/pandapower)

Install dependencies:
```bash
pip install -r requirements.txt
```

## Usage

Run the MCP server:
```bash
python panda_mcp.py
```

Configure in your MCP client (e.g., Cursor, Claude Desktop):
```json
{
  "mcpServers": {
    "pandapower": {
      "command": "python",
      "args": ["pandapower/panda_mcp.py"]
    }
  }
}
```

## Available Tools

- **create_empty_network()**: Create an empty pandapower network.
- **load_network(file_path: str)**: Load a network from a `.json` file.
- **load_network_from_any(...)**: Load any PowerIO-readable case, or one selected entry of a PowerIO IR collection.
- **load_network_from_json(...)**: Load serialized PowerIO IR, or one selected entry of it, without staging a file.
- **export_network_to_format(to_format: str)**: Export the active network through PowerIO's native writer.
- **run_power_flow(algorithm, calculate_voltage_angles, max_iteration, tolerance_mva)**: Run power flow analysis (Newton-Raphson or Backward/Forward Sweep).
- **run_contingency_analysis(contingency_type, elements, max_contingencies)**: Run topology-aware N-1 or simultaneous N-2 contingency analysis on selected in-service elements. N-2 evaluates unordered outage pairs and rejects requests exceeding the configurable candidate limit (default 10,000).
- **assess_line_mva_after_outages(outage_line_ids, monitor_line_id, limit_mva)**: Measure both terminals of one surviving line after a specified pair of line outages and compare them with a supplied MVA rating. This complements the topology and percentage-loading assessment introduced in [#156](https://github.com/Power-Agent/PowerMCP/pull/156).
- **get_network_info()**: Get statistics and data for buses, lines, transformers, generators, loads, and switches.

## Prompt Example

For a monitored-line MVA check, use `get_network_info` to read the native
integer line IDs. For example, if 10, 20 and 30 are in-service lines in the
loaded network, call `assess_line_mva_after_outages` with
`{"outage_line_ids":[10,20],"monitor_line_id":30,"limit_mva":100.0}`.
The tool solves both outages simultaneously on a copy using flat-start Newton
AC power flow with one slack, fixed PQ demand and reactive-limit switching off.
It returns signed P/Q entering each physical terminal, both MVA magnitudes,
and the declared rating minus the larger magnitude. A negative margin flags
that line. Invalid IDs, disconnected networks and failed solves return no
verdict. Existing contingency tools compare current-based percentage loading.

Could you perform an N-1 contingency analysis using Pandapower on the case file `yourpath\PowerMCP\pandapower\test_case.json`? Based on the results, please provide suggestions for enhancing the system's security.

## Resources

- [Pandapower Documentation](https://pandapower.readthedocs.io/)
