# Test fixtures

- `case9.m`: the MATPOWER 9 bus case (BSD 3-Clause, PSERC and contributors).
- `powerworld/ACTIVSg200.pwd`: the PowerWorld display fixture the powerio
  tests decode; see `.gitignore` for why it stays tracked.
- `opendss/fourwire_linecode.dss`: an original four wire OpenDSS feeder from the
  powerio test suite (`tests/data/dist/micro`, CC BY 4.0), used to exercise the
  explicit multiconductor to balanced transformation at the solver boundary.
- `tara/`: synthetic TARA fixtures written for the TARA server tests (no client
  data): two small PSS/E RAW cases (`case33.raw`, version 33, and `case35.raw`,
  version 35), a contingency file, and `job/`, a batch job folder with
  TARA-format CSV reports and a `tara.log`. `.gitignore` keeps the `.raw` and
  `.log` files tracked.
