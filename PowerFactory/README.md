# DIgSILENT PowerFactory MCP Agent

Connect an AI assistant to DIgSILENT PowerFactory to inspect models, run
calculations and fault simulations, build equipment, and export results.

Transformer saturation has a restricted, opt-in `native_polynomial` mode with
its original 60 Hz point and eight explicit lossy FT-61 corners.
FT-63 passed all eight out-of-service creator readbacks with zero calculations.
A later lab readback matched the FT-61 source type, including its zero-sequence split, so the lossy FT-61 EMT results apply to the creator's type data at these eight corners. The creator's own types have not been run in EMT.
Defaults and existing random sampling remain unchanged. FT-40/FT-41 cover
isolated native-characteristic diagnostics, not the paper's complete model.
FT-42 records integrated creator creation/readback without simulation; see [scope and restrictions](references/evemtbench.md#restricted-native-polynomial-saturation-equivalent).

## Architecture

For subsequent bounded local SP4/Yzn electrical-response evidence and its retained
failures, warnings, GUI-only scope and capture gaps, see
[FT-60 validation status](references/local_transformer_validation.md).
The restricted `yzn_ft60` creator option below is backed by that evidence. Defaults are unchanged.

```text
Claude / AI assistant
        │ MCP protocol
        ▼
MCP_PowerFactory.py                    MCP Python SDK 2 server
        │ Python calls
        ▼
Agent_DIgSILENT.py                     Simulation and shared PowerFactory helpers
        │
        ├── Inherits EvEMTBenchMixin from evemtbench.py
        │       ├── Reads data/evemtbench_*.json
        │       ├── Lists catalogs, filters and creation parameters
        │       └── Plans, creates, verifies and rolls back equipment
        │
        │ Simulation, inspection, export and equipment-creation calls
        ▼
DIgSILENT PowerFactory
        │
        ▼
Outputs: CSV results, PNG plots, diagram PDF, optional .pfd export
```

`evemtbench.py` is part of the agent layer, not a separate MCP server.
Catalog listing returns JSON data without opening PowerFactory. Equipment
creation and simulation require a PowerFactory connection.

## Features

- Model inspection, parameter changes, and study-case management.
- Load flow, short-circuit, contingency analysis, and RMS fault simulations.
- Grid bootstrap, component management, and seven EvEMTBench equipment catalogs.
- CSV results, PNG plots, single-line PDF export, and optional project export.

## Implemented Functions

| Task | Main tools | Guide |
|---|---|---|
| Inspect models | `list_components`, `list_objects`, `get_parameters` | [Tool reference](references/tool_guide.md#implemented-functions) |
| Manage study cases and imports | `list_study_cases`, `create_study_case`, `import_project` | [Examples](references/tool_guide.md#prompt-examples) |
| Run calculations | `run_loadflow`, `run_short_circuit` | [Tool reference](references/tool_guide.md#implemented-functions) |
| Simulate faults and read results | `run_custom_case`, `run_simulation`, `read_results_csv` | [Configuration and outputs](references/tool_guide.md#configuration) |
| Run contingency analysis | `list_contingencies`, `run_contingency_analysis`, `get_contingency_summary` | [Contingency tools](references/tool_guide.md#implemented-functions) |
| Bootstrap grids and buses | `create_grid_with_buses` | [Bootstrap](references/tool_guide.md#greenfield-grid-bootstrap) |
| Add or delete equipment | `add_component`, `delete_component` | [Component management](references/tool_guide.md#component-management) |
| Build paper-backed equipment | `list_evemtbench_components`, `create_evemtbench_component` | [EvEMTBench](#evemtbench-equipment) |
| Export a diagram | `export_active_grid_pdf` | [Export behavior](references/tool_guide.md#automated-tests-and-validation-reports) |

The [detailed guide](references/tool_guide.md) contains full tool and agent-method
inventories, parameter examples, and prompt examples.

## EvEMTBench Equipment

Two public MCP tools cover seven component families:

- `list_evemtbench_components(component_type, filters)` reads catalog data and
  returns source information, available filters, and creation parameters.
- `create_evemtbench_component(component_type, parameters)` previews or creates
  equipment using the selected catalog.

Supported types: `transformer`, `overhead_line`, `underground_cable`,
`external_grid`, `load`, `synchronous_machine`, and `grounding`.

`grounding` creates the solid, resistive or resonant neutral grounding of
Table 16 on a 20 or 110 kV busbar. FT-66 passed 32 earth faults at the ends of the
Table 16 ranges and eight EMT runs. See the
[grounding section](references/tool_guide.md#evemtbench-neutral-grounding).

Discover a line profile without opening PowerFactory:

```python
list_evemtbench_components(
    component_type="overhead_line",
    filters={"voltage_kv": 110, "profile": "p50"},
)
```

Preview a load in an existing grid with a compatible bus:

```python
create_evemtbench_component(
    component_type="load",
    parameters={
        "voltage_kv": 20,
        "load_name": "Research Load",
        "bus_name": "MV Bus",
        "grid_name": "Research Grid",
        "seed": 42,
        "out_of_service": True,
        "confirmation": "",
    },
)
```

These are MCP tool-call examples. An empty confirmation creates nothing.
Inspect the preview, then repeat the same request with the exact returned
`confirmation_required` string to apply it. If inputs or resolved project
state change, obtain a fresh preview.

Choose the catalog class or profile explicitly; a paper table alone does not
select equipment. See the [equipment examples](references/tool_guide.md#evemtbench-transformer-database-and-creator),
[source mappings](references/evemtbench.md), and
[component catalog](references/evemtbench_component_catalog.md).

### Scope and safety

- Bootstrap requires an active project and study case. It does not create a
  project or a single-line diagram.
- Lines and cables use sequence equivalents, not geometric ULM models.
  Supply a suitable engineering current rating.
- Transformer zero sequence and saturation are opt-in. The Table 10 modes are
  impedance equivalents, and the Table 12 mode is the native EMT polynomial,
  tested at no load, under load and during one cleared earth fault. Physical
  core and limb response and the complete paper saturation model remain
  unsupported.
  Loads default to constant power; opt-in `load_model="zip"` creates a new
  type for voltage-dependent load flow. Separate `load_model="zip_rms"` adds
  explicit zero-time-constant settings for restricted balanced 50 Hz RMS
  voltage response; integrated creation/readback passed. EMT is unvalidated.
  Synchronous-machine creation supports round rotors only.
- Sampled research inputs need engineering review. Retained-value checks do not
  establish a complete dynamic model or suitability for an energized network.
- Preview/confirmation applies to EvEMTBench creation, bootstrap, and deletion.
  Other tools, including `add_component` and `modify_parameter`, can change
  the model immediately. Inspect returned status and partial-change warnings.

When upgrading from specialized MCP tools, migrate to the two unified tools
and refresh the client's tool list. Internal Python helpers remain available.
See the [detailed guide](references/tool_guide.md) for per-family constraints.

## Configuration

Copy [simulation_config.example.json](simulation_config.example.json) to
`simulation_config.json`. Set the project, study case, output paths, and fault
cases. Do not commit this machine-specific file. Configure
`POWERFACTORY_PYTHON_PATH` or `PYTHONPATH` for the PowerFactory Python module.
See the [configuration guide](references/tool_guide.md#configuration) for details.

## Output Structure

Each run writes CSV results and PNG plots beneath `output_dir/run_label/`,
with an optional `.pfd` project export. See the
[output example](references/tool_guide.md#output-structure).

## Requirements

A licensed Windows installation of PowerFactory with its Python interface is
required for simulations and model changes. Catalog listing works offline.
Use a Python version supported by your PowerFactory installation.
See [INSTALL.txt](INSTALL.txt) and [requirements.txt](requirements.txt) for setup
and dependencies.

## Quick Start

From the `PowerFactory` directory, with your virtual environment active:

```powershell
python -m pip install -r requirements.txt
Copy-Item simulation_config.example.json simulation_config.json
python MCP_PowerFactory.py --transport stdio
```

Before starting the server, configure your project and output paths as described
above. See [INSTALL.txt](INSTALL.txt) for MCP client configuration.

Once connected, start with `ping`, then inspect the context using
`get_active_project` and `get_active_study_case` before requesting changes.

## Prompt Examples

> Inspect the active project and study case, then list ten buses without changes.

> Preview a 20 kV EvEMTBench load on MV Bus in Research Grid using seed 42.
> Return the sampled values and confirmation phrase without creating anything.

See [more prompts](references/tool_guide.md#prompt-examples) for calculations,
fault simulations, component management, and exports.

## EvEMTBench Data Source

Equipment catalogs use [EvEMTBench (Kordowich et al., 2026)](https://arxiv.org/abs/2608.19777).
See [source mappings and limitations](references/evemtbench.md).

## License

MIT

## Automated Tests and Validation Reports

From the repository root:

```powershell
python -m pytest PowerFactory/tests -q
```

The installed-wheel smoke check,
[`check_evemtbench_wheel.py`](tests/check_evemtbench_wheel.py), runs separately
in CI against an installed package outside the checkout. Automated tests do
not replace licensed-runtime validation.

Live records and contribution and function-test reports are indexed in
[`evidence/`](evidence/README.md). See the
[validation notes](references/tool_guide.md#automated-tests-and-validation-reports)
for confirmation binding and PDF diagram restoration limitations.

Additional restricted zero-sequence modes are `dyn5_equivalent` (0.4 MVA,
20/0.4 kV Dyn5) and `ynd11_25_equivalent` (25 MVA, 110/20 kV YNd11).
Both require 50/60 Hz, seed 42, explicit fixed midpoint ratios and out-of-service
creation. FT-43/FT-44 cover type round trips and isolated lossless fault controls;
FT-45 records four creator creations/readbacks as compiled pasted evidence,
with incomplete raw creation captures and three missing independent type fields.
Defaults and existing modes remain
unchanged. See [scope and limits](references/evemtbench.md#additional-restricted-table-10-equivalents).

`voltage_class="Block"` has a restricted midpoint-nameplate opt-in with explicit
generator MVA and HV inputs, same-band rating pairs, 50/60 Hz and out-of-service
creation. FT-46 covers copied type retention; FT-47 adds sixteen complete
creation offloads and final aggregate readbacks, with historical preview,
individual-envelope and pre-creation-baseline capture gaps. No sizing or
electrical-response validation for those earlier checks. FT-64 passed readback
and loaded load flow for the 14 additional Table 11 ratings in both modes.
The optional `block_ynd11_equivalent` mode uses explicit Table 10 midpoint
ratios. FT-62 passed 16 readbacks and 32 loaded HV faults for this linear
impedance equivalent, and FT-64 passed 56 readbacks and 112 loaded HV faults
for the additional ratings. Readback confirms the leakage split.
See [block limits](references/evemtbench.md#restricted-block-voltage-selection).

The `table10_midpoint` mode resolves Table 10 midpoint ratios for Dyn5, YNd11
and YNyn0 transformers of the main classes. FT-64 passed 112 readbacks and 224
loaded faults at 50 and 60 Hz. Physical core response is outside scope.
See [midpoint coverage](references/evemtbench.md#table-10-midpoint-coverage).

YNd5, lossy Yzn5, seeded values from Tables 10 to 12 (`table10_sampled`) and
saturation for every class (`table12_polynomial`) are available as options.
With both Table 10 modes the transformer is built out of service and switched on
after its readback, unless you pass `out_of_service=True`. Creation in service
has not been validated in PowerFactory yet. FT-65 passed 56 readbacks, load
flows and voltage angles, 112 loaded faults and 24 no-load EMT runs at selected
ratings and seeds. The native saturation curve gives a higher no-load current
at rated voltage than Table 11.
`table12_author_table` writes the author script's table instead and keeps the
Table 11 value. FT-67 passed eight readbacks and 28 EMT runs without load.
FT-68 passed eight EMT runs of both curves under load and during one cleared
earth fault.
See [options and limits](references/evemtbench.md#ynd5-yzn5-seeded-sampling-and-saturation).

YNyn has a restricted diagnostic opt-in, `zero_sequence_model="ynyn_author_equivalent"`:
100 MVA 380/110 kV YNyn0, 50/60 Hz, seed=42, R0/R1=1 and one of four explicit
X0/X1 midpoints. It keeps native internal delta off and requires out-of-service
creation. The fixed diagnostic nameplate disables no-load losses/current;
this is not full YNyn sampling or physical core/delta support. Defaults remain
unchanged. FT-52 verifies eight integrated out-of-service creations/readbacks;
electrical response of those integrated objects is not validated. See
[YNyn limits](references/ynyn_restricted_creation.md).

`ynyn_physical_delta_equivalent` is a separate restricted diagnostic creator with
four explicit FT-53 controls, native internal delta on and out-of-service creation
only. FT-54 verifies eight fresh creations/readbacks, not integrated electrical
response; defaults are unchanged. See
[physical-delta restrictions](references/physical_delta_restricted_creation.md).

Yzn5 has a restricted opt-in, `zero_sequence_model="yzn_ft60"` with an exact
`yzn_profile` ID from the 56 FT-60 rows (160 or 250 kVA, 20/0.4 kV, 50/60 Hz).
It requires out-of-service creation into a grid at the profile frequency, and
defaults are unchanged. See
[FT-60 validation status](references/local_transformer_validation.md).
