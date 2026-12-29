"""EvEMTBench catalogs and guarded component builders for PowerFactory."""

import hashlib
import inspect
import json
import math
import random
from typing import Any, Optional, get_args


class EvEMTBenchMixin:
    _evemtbench_creators = {
        "transformer": "create_evemtbench_transformer",
        "overhead_line": "create_evemtbench_line",
        "underground_cable": "create_evemtbench_cable",
        "external_grid": "create_evemtbench_external_grid",
        "load": "create_evemtbench_load",
        "synchronous_machine": "create_evemtbench_synchronous_machine",
        "grounding": "create_evemtbench_grounding",
    }

    @staticmethod
    def _evemtbench_parameter_schema(method):
        schema = {}
        types = {str: "string", float: "number", int: "integer", bool: "boolean"}
        for name, parameter in inspect.signature(method).parameters.items():
            if name.startswith("_"):
                continue
            annotation = parameter.annotation
            arguments = get_args(annotation)
            nullable = type(None) in arguments
            if nullable:
                annotation = next(arg for arg in arguments if arg is not type(None))
            entry = {
                "type": types.get(annotation, str(annotation)),
                "required": parameter.default is inspect.Parameter.empty,
            }
            if nullable:
                entry["nullable"] = True
            if parameter.default is not inspect.Parameter.empty:
                entry["default"] = parameter.default
            schema[name] = entry
        return schema

    @classmethod
    def list_evemtbench_components(cls, component_type: str, filters=None):
        """List one component catalog and its creation inputs without PowerFactory."""
        listings = {
            "transformer": "list_evemtbench_transformer_profiles",
            "overhead_line": "list_evemtbench_line_profiles",
            "underground_cable": "list_evemtbench_cable_profiles",
            "external_grid": "list_evemtbench_external_grid_profiles",
            "load": "list_evemtbench_load_profiles",
            "synchronous_machine": "list_evemtbench_synchronous_machine_profiles",
            "grounding": "list_evemtbench_grounding_profiles",
        }
        kind = str(component_type or "").strip().lower().replace("-", "_")
        if kind not in listings:
            return {
                "success": False,
                "component_type": kind,
                "supported_component_types": list(listings),
                "message": "component_type must be one of: " + ", ".join(listings),
            }
        listing = getattr(cls, listings[kind])
        metadata = {
            "component_type": kind,
            "available_filters": cls._evemtbench_parameter_schema(listing),
            "creation_parameters": cls._evemtbench_parameter_schema(
                getattr(cls, cls._evemtbench_creators[kind])
            ),
        }
        if filters is None:
            filters = {}
        if not isinstance(filters, dict):
            return {"success": False, "message": "filters must be an object", **metadata}
        try:
            inspect.signature(listing).bind(**filters)
        except TypeError as exc:
            return {"success": False, "message": f"Invalid {kind} filters: {exc}", **metadata}
        return {**listing(**filters), **metadata}

    @classmethod
    def _rollback_equipment_type(cls, equipment_folder, created_type,
                                 created_folder, type_name, type_class, folder_name):
        """Remove only objects made by this call and report survivors."""
        remaining_type = False
        remaining_folder = False
        if created_type is not None:
            try:
                created_type.Delete()
            except Exception:
                pass
            try:
                remaining_type = bool(cls._find_named_contents(
                    equipment_folder, type_name, type_class,
                ))
            except Exception:
                remaining_type = True
        if created_folder is not None:
            try:
                if not (created_folder.GetContents("*", 0) or []):
                    created_folder.Delete()
            except Exception:
                pass
            try:
                remaining_folder = bool(cls._find_named_contents(
                    equipment_folder, folder_name, "IntPrjfolder",
                ))
            except Exception:
                remaining_folder = True
        rolled_back = None
        if created_type is not None or created_folder is not None:
            rolled_back = not remaining_type and not remaining_folder
        return {
            "rolled_back": rolled_back,
            "type_created": remaining_type,
            "remaining_type": type_name if remaining_type else None,
        }

    @staticmethod
    def _creation_confirmation_token(readable_prefix: str, plan: dict[str, Any]) -> str:
        """Bind confirmation to a canonical, lossless representation of the plan."""
        canonical_plan = json.dumps(
            plan,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        digest = hashlib.sha256(canonical_plan.encode("utf-8")).hexdigest()
        return f"{readable_prefix} plan={digest}"

    @staticmethod
    def _find_named_contents(parent, name: str, class_name: str):
        requested = str(name or "").strip()
        # GetContents name patterns are case-sensitive; match names in Python.
        return [
            obj
            for obj in (
                parent.GetContents(f"*.{class_name}", 1) or []
            )
            if str(obj.GetAttribute("loc_name")).casefold()
            == requested.casefold()
        ]

    @classmethod
    def _load_evemtbench_database(cls):
        """Load and validate the versioned transformer source database."""
        with open(cls._evemtbench_database_file, "r", encoding="utf-8") as stream:
            database = json.load(stream)

        if database.get("schema_version") != 1:
            raise RuntimeError("Unsupported EvEMTBench database schema")
        classes = database.get("classes")
        vector_groups = database.get("vector_groups")
        if not isinstance(classes, dict) or not classes:
            raise RuntimeError("EvEMTBench database has no transformer classes")
        if not isinstance(vector_groups, dict) or not vector_groups:
            raise RuntimeError("EvEMTBench database has no vector groups")
        frequencies = database.get("sampling", {}).get(
            "nominal_frequencies_hz"
        )
        if frequencies != [50.0, 60.0]:
            raise RuntimeError("EvEMTBench database has invalid frequencies")

        def validate_spec(spec, label):
            if not isinstance(spec, dict):
                raise RuntimeError(f"Invalid numeric specification: {label}")
            if set(spec) == {"value"}:
                values = (spec["value"],)
            elif set(spec) == {"min", "max"}:
                values = (spec["min"], spec["max"])
                if float(values[0]) > float(values[1]):
                    raise RuntimeError(f"Invalid interval ordering: {label}")
            else:
                raise RuntimeError(f"Invalid numeric specification: {label}")
            if any(
                isinstance(value, bool) or not math.isfinite(float(value))
                for value in values
            ):
                raise RuntimeError(f"Non-finite database value: {label}")

        parameter_names = (
            "short_circuit_voltage_pct",
            "winding_losses_kw",
            "no_load_losses_kw",
            "no_load_current_pct",
        )
        for class_name, transformer_class in classes.items():
            for voltage_name in ("high_voltage_kv", "low_voltage_kv"):
                voltage = transformer_class.get(voltage_name)
                if (
                    isinstance(voltage, bool)
                    or not math.isfinite(float(voltage))
                    or float(voltage) <= 0
                ):
                    raise RuntimeError(
                        f"Invalid {voltage_name} for transformer class {class_name}"
                    )
            ratings = transformer_class.get("ratings")
            if not isinstance(ratings, list) or not ratings:
                raise RuntimeError(
                    f"No ratings for transformer class {class_name}"
                )
            seen_ratings = set()
            for index, rating in enumerate(ratings):
                rated_power = float(rating.get("rated_power_mva"))
                if not math.isfinite(rated_power) or rated_power <= 0:
                    raise RuntimeError(
                        f"Invalid rating for transformer class {class_name}"
                    )
                if rated_power in seen_ratings:
                    raise RuntimeError(
                        f"Duplicate rating for transformer class {class_name}: "
                        f"{rated_power:g}"
                    )
                seen_ratings.add(rated_power)
                for parameter_name in parameter_names:
                    validate_spec(
                        rating.get(parameter_name),
                        f"{class_name}.ratings[{index}].{parameter_name}",
                    )
                groups = rating.get("vector_groups")
                if not isinstance(groups, list) or not groups:
                    raise RuntimeError(
                        f"No vector group for {class_name} rating {rated_power:g}"
                    )
                unknown = sorted(set(groups) - set(vector_groups))
                if unknown:
                    raise RuntimeError(
                        f"Unknown vector group(s): {', '.join(unknown)}"
                    )
        return database

    @classmethod
    def _load_evemtbench_sequence_database(cls, path: str, label: str):
        """Load and validate a versioned line/cable sequence database."""
        with open(path, "r", encoding="utf-8") as stream:
            database = json.load(stream)

        if database.get("schema_version") != 1:
            raise RuntimeError(
                f"Unsupported EvEMTBench {label} database schema"
            )
        if database.get("nominal_frequencies_hz") != [50.0, 60.0]:
            raise RuntimeError(
                f"EvEMTBench {label} database has invalid frequencies"
            )
        profiles = database.get("profiles")
        if profiles != ["p05", "p50", "p95"]:
            raise RuntimeError(
                f"EvEMTBench {label} database has invalid profiles"
            )
        classes = database.get("classes")
        if not isinstance(classes, dict) or not classes:
            raise RuntimeError(
                f"EvEMTBench {label} database has no voltage classes"
            )

        parameter_names = (
            "r1_ohm_per_km",
            "x1_ohm_per_km",
            "c1_nf_per_km",
            "r0_ohm_per_km",
            "x0_ohm_per_km",
            "c0_nf_per_km",
        )
        for class_name, line_class in classes.items():
            voltage = float(line_class.get("nominal_voltage_kv"))
            if not math.isfinite(voltage) or voltage <= 0:
                raise RuntimeError(
                    f"Invalid nominal voltage for line class {class_name}"
                )
            length = line_class.get("length_km")
            if (
                not isinstance(length, dict)
                or set(length) != {"min", "max"}
                or float(length["min"]) <= 0
                or float(length["min"]) > float(length["max"])
            ):
                raise RuntimeError(
                    f"Invalid length range for line class {class_name}"
                )
            electrical = line_class.get("electrical_profiles")
            if not isinstance(electrical, dict) or list(electrical) != profiles:
                raise RuntimeError(
                    f"Invalid electrical profiles for line class {class_name}"
                )
            for profile_name, profile in electrical.items():
                if set(profile) != set(parameter_names):
                    raise RuntimeError(
                        f"Invalid {profile_name} fields for line class "
                        f"{class_name}"
                    )
                if any(
                    not math.isfinite(float(profile[name]))
                    or float(profile[name]) < 0
                    for name in parameter_names
                ):
                    raise RuntimeError(
                        f"Invalid {profile_name} values for line class "
                        f"{class_name}"
                    )
        return database

    @classmethod
    def _load_evemtbench_line_database(cls):
        """Load and validate the versioned overhead-line source database."""
        return cls._load_evemtbench_sequence_database(
            cls._evemtbench_line_database_file,
            "line",
        )

    @classmethod
    def _load_evemtbench_cable_database(cls):
        """Load and validate the versioned underground-cable database."""
        return cls._load_evemtbench_sequence_database(
            cls._evemtbench_cable_database_file,
            "cable",
        )

    @classmethod
    def _load_evemtbench_external_grid_database(cls):
        """Load and validate the versioned external-grid source database."""
        with open(
            cls._evemtbench_external_grid_database_file,
            "r",
            encoding="utf-8",
        ) as stream:
            database = json.load(stream)

        if database.get("schema_version") != 1:
            raise RuntimeError(
                "Unsupported EvEMTBench external-grid database schema"
            )
        classes = database.get("classes")
        if not isinstance(classes, dict) or not classes:
            raise RuntimeError(
                "EvEMTBench external-grid database has no voltage classes"
            )
        parameters = (
            "short_circuit_power_mva",
            "positive_sequence_r_x",
            "x0_x1",
            "zero_sequence_r_x",
            "voltage_setpoint_pu",
            "initial_phase_angle_deg",
        )
        seen_voltages = set()
        for class_name, source_class in classes.items():
            voltages = source_class.get("nominal_voltages_kv")
            if not isinstance(voltages, list) or not voltages:
                raise RuntimeError(
                    f"No nominal voltages for external-grid class {class_name}"
                )
            for raw_voltage in voltages:
                voltage = float(raw_voltage)
                if not math.isfinite(voltage) or voltage <= 0:
                    raise RuntimeError(
                        f"Invalid nominal voltage for external-grid class "
                        f"{class_name}"
                    )
                if voltage in seen_voltages:
                    raise RuntimeError(
                        f"Duplicate external-grid voltage: {voltage:g}"
                    )
                seen_voltages.add(voltage)
            for parameter in parameters:
                interval = source_class.get(parameter)
                if (
                    not isinstance(interval, dict)
                    or set(interval) != {"min", "max"}
                ):
                    raise RuntimeError(
                        f"Invalid {parameter} interval for external-grid "
                        f"class {class_name}"
                    )
                lower = float(interval["min"])
                upper = float(interval["max"])
                if (
                    not math.isfinite(lower)
                    or not math.isfinite(upper)
                    or lower > upper
                ):
                    raise RuntimeError(
                        f"Invalid {parameter} interval for external-grid "
                        f"class {class_name}"
                    )
                if parameter != "initial_phase_angle_deg" and lower <= 0:
                    raise RuntimeError(
                        f"Invalid {parameter} interval for external-grid "
                        f"class {class_name}"
                    )
        return database

    @classmethod
    def _load_evemtbench_load_database(cls):
        """Load and validate the versioned Table 5 load database."""
        with open(
            cls._evemtbench_load_database_file,
            "r",
            encoding="utf-8",
        ) as stream:
            database = json.load(stream)

        if database.get("schema_version") != 1:
            raise RuntimeError("Unsupported EvEMTBench load database schema")
        classes = database.get("classes")
        if not isinstance(classes, dict) or not classes:
            raise RuntimeError("EvEMTBench load database has no voltage classes")
        seen_voltages = set()
        for class_name, load_class in classes.items():
            voltage = float(load_class.get("nominal_voltage_kv"))
            if not math.isfinite(voltage) or voltage <= 0:
                raise RuntimeError(
                    f"Invalid nominal voltage for load class {class_name}"
                )
            if voltage in seen_voltages:
                raise RuntimeError(f"Duplicate load voltage: {voltage:g}")
            seen_voltages.add(voltage)

            if voltage == 20.0:
                intervals = ("apparent_power_mva",)
            else:
                intervals = (
                    "active_power_mw",
                    "reactive_power_mvar",
                )
            for parameter in intervals:
                interval = load_class.get(parameter)
                if (
                    not isinstance(interval, dict)
                    or set(interval) != {"min", "max"}
                ):
                    raise RuntimeError(
                        f"Invalid {parameter} interval for load class "
                        f"{class_name}"
                    )
                lower = float(interval["min"])
                upper = float(interval["max"])
                if (
                    not math.isfinite(lower)
                    or not math.isfinite(upper)
                    or lower < 0
                    or lower > upper
                ):
                    raise RuntimeError(
                        f"Invalid {parameter} interval for load class "
                        f"{class_name}"
                    )

        power_factor = database.get("twenty_kv_power_factor")
        if not isinstance(power_factor, dict):
            raise RuntimeError("EvEMTBench load database has no power factor")
        inductive = float(power_factor.get("inductive_min"))
        capacitive = float(power_factor.get("capacitive_min"))
        if not 0 < inductive <= 1 or not 0 < capacitive <= 1:
            raise RuntimeError("EvEMTBench load database has invalid power factor")
        rms = database.get("powerfactory", {}).get("rms_zip_model")
        if not isinstance(rms, dict):
            raise RuntimeError("EvEMTBench load database requires rms_zip_model")
        for field in ("scope", "parameter_basis", "validation", "limitations"):
            if not isinstance(rms.get(field), str) or not rms[field].strip():
                raise RuntimeError(f"Invalid rms_zip_model {field}")
        for field, expected in (("voltage_kv", 20.), ("grid_frequency_hz", 50.)):
            value = rms.get(field)
            if type(value) not in (int, float) or not math.isfinite(value) or value != expected:
                raise RuntimeError(f"rms_zip_model {field} must be {expected:g}")
        expected_attributes = dict(loddy=100, i_nln=1, t1=0., tpf=0., tqf=0.,
                                   tpu=0., tqu=0., kpf=0., kqf=0.)
        attributes = rms.get("type_attributes")
        if not isinstance(attributes, dict) or set(attributes) != set(expected_attributes):
            raise RuntimeError("Invalid rms_zip_model type_attributes")
        for field, expected in expected_attributes.items():
            value = attributes[field]
            if type(value) not in (int, float) or not math.isfinite(value) or value != expected:
                raise RuntimeError(f"Unsupported rms_zip_model type_attributes.{field}: expected {expected:g}")
        return database

    @classmethod
    def _load_evemtbench_synchronous_machine_database(cls):
        """Load and validate the versioned Table 13 machine catalog."""
        with open(
            cls._evemtbench_synchronous_machine_database_file,
            "r",
            encoding="utf-8",
        ) as stream:
            database = json.load(stream)

        if database.get("schema_version") != 1:
            raise RuntimeError(
                "Unsupported EvEMTBench synchronous-machine database schema"
            )
        classes = database.get("classes")
        if not isinstance(classes, dict) or set(classes) != {
            "salient_pole",
            "round_rotor",
        }:
            raise RuntimeError(
                "EvEMTBench synchronous-machine database must contain "
                "salient_pole and round_rotor classes"
            )
        for class_name, profile in classes.items():
            for parameter in (
                "rated_apparent_power_mva",
                "rated_power_factor",
            ):
                interval = profile.get(parameter)
                if (
                    not isinstance(interval, dict)
                    or set(interval) != {"min", "max"}
                ):
                    raise RuntimeError(
                        f"Invalid {parameter} interval for synchronous-machine "
                        f"class {class_name}"
                    )
                lower = float(interval["min"])
                upper = float(interval["max"])
                if (
                    not math.isfinite(lower)
                    or not math.isfinite(upper)
                    or lower <= 0
                    or lower > upper
                ):
                    raise RuntimeError(
                        f"Invalid {parameter} interval for synchronous-machine "
                        f"class {class_name}"
                    )
            if not isinstance(profile.get("parameters"), dict):
                raise RuntimeError(
                    f"Synchronous-machine class {class_name} has no parameters"
                )
        rules = database.get("rated_voltage_rule")
        if not isinstance(rules, list) or len(rules) != 4:
            raise RuntimeError(
                "EvEMTBench synchronous-machine voltage rule is invalid"
            )
        return database

    @classmethod
    def list_evemtbench_line_profiles(
        cls,
        voltage_kv: Optional[float] = None,
        profile: str = "",
    ) -> dict[str, Any]:
        """List executable overhead-line profiles without opening PowerFactory."""
        try:
            database = cls._load_evemtbench_line_database()
            requested_profile = str(profile or "").strip().lower()
            if requested_profile and requested_profile not in database["profiles"]:
                return {
                    "success": False,
                    "message": "profile must be one of: "
                    + ", ".join(database["profiles"]),
                }

            if voltage_kv is None:
                selected = database["classes"]
            else:
                if isinstance(voltage_kv, bool):
                    return {
                        "success": False,
                        "message": "voltage_kv must be a number",
                    }
                requested_voltage = float(voltage_kv)
                selected = {
                    name: value
                    for name, value in database["classes"].items()
                    if math.isclose(
                        float(value["nominal_voltage_kv"]),
                        requested_voltage,
                    )
                }
                if not selected:
                    available = ", ".join(database["classes"])
                    return {
                        "success": False,
                        "message": "voltage_kv must be one of: " + available,
                    }

            results = []
            for class_name, line_class in selected.items():
                item = {
                    "voltage_class": class_name,
                    "nominal_voltage_kv": line_class["nominal_voltage_kv"],
                    "length_km": line_class["length_km"],
                    "electrical_profiles": line_class["electrical_profiles"],
                }
                if requested_profile:
                    item["electrical_profiles"] = {
                        requested_profile: line_class["electrical_profiles"][
                            requested_profile
                        ]
                    }
                if "rated_current_guidance_ka" in line_class:
                    item["rated_current_guidance_ka"] = line_class[
                        "rated_current_guidance_ka"
                    ]
                results.append(item)
            return {
                "success": True,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "component_type": "overhead_line_sequence_equivalent",
                "nominal_frequencies_hz": database[
                    "nominal_frequencies_hz"
                ],
                "returned_count": len(results),
                "results": results,
                "powerfactory": database["powerfactory"],
                "catalog_only": database["catalog_only"],
            }
        except (TypeError, ValueError):
            return {"success": False, "message": "voltage_kv must be a number"}
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    @classmethod
    def list_evemtbench_cable_profiles(
        cls,
        profile: str = "",
    ) -> dict[str, Any]:
        """List executable 20 kV cable profiles without PowerFactory."""
        try:
            database = cls._load_evemtbench_cable_database()
            requested_profile = str(profile or "").strip().lower()
            if requested_profile and requested_profile not in database["profiles"]:
                return {
                    "success": False,
                    "message": "profile must be one of: "
                    + ", ".join(database["profiles"]),
                }

            cable_class = database["classes"]["20"]
            electrical = cable_class["electrical_profiles"]
            if requested_profile:
                electrical = {requested_profile: electrical[requested_profile]}
            return {
                "success": True,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "component_type": "underground_cable_sequence_equivalent",
                "nominal_frequencies_hz": database[
                    "nominal_frequencies_hz"
                ],
                "returned_count": 1,
                "results": [{
                    "voltage_class": "20",
                    "nominal_voltage_kv": cable_class["nominal_voltage_kv"],
                    "length_km": cable_class["length_km"],
                    "electrical_profiles": electrical,
                }],
                "construction": database["construction"],
                "powerfactory": database["powerfactory"],
                "catalog_only": database["catalog_only"],
            }
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    @classmethod
    def _evemtbench_line_plan(
        cls,
        voltage_kv: float,
        nominal_frequency_hz: float,
        rated_current_ka: float,
        profile: str,
        type_name: str,
    ):
        database = cls._load_evemtbench_line_database()
        class_name, line_class = next(
            (
                (name, value)
                for name, value in database["classes"].items()
                if math.isclose(
                    float(value["nominal_voltage_kv"]),
                    voltage_kv,
                )
            ),
            (None, None),
        )
        if line_class is None:
            raise RuntimeError(
                "voltage_kv must be one of: "
                + ", ".join(database["classes"])
            )
        if profile not in database["profiles"]:
            raise RuntimeError(
                "profile must be one of: " + ", ".join(database["profiles"])
            )
        values = line_class["electrical_profiles"][profile]
        capacitance_factor = float(
            database["powerfactory"]["capacitance_conversion_factor"]
        )
        attributes = {
            "uline": voltage_kv,
            "sline": rated_current_ka,
            "frnom": nominal_frequency_hz,
            "rline": float(values["r1_ohm_per_km"]),
            "xline": float(values["x1_ohm_per_km"]),
            "cline": float(values["c1_nf_per_km"]) * capacitance_factor,
            "rline0": float(values["r0_ohm_per_km"]),
            "xline0": float(values["x0_ohm_per_km"]),
            "cline0": float(values["c0_nf_per_km"]) * capacitance_factor,
        }
        return class_name, line_class, {
            "name": type_name,
            "catalog_id": database["catalog_id"],
            "source_tables": line_class["source_tables"],
            "profile": profile,
            "parameters": {
                "nominal_voltage_kv": voltage_kv,
                "nominal_frequency_hz": nominal_frequency_hz,
                "rated_current_ka": rated_current_ka,
                **values,
            },
            "powerfactory_attributes": attributes,
            "capacitance_conversion": "nF/km to uF/km (multiply by 0.001)",
            "model": database["powerfactory"]["model"],
        }

    @classmethod
    def _evemtbench_cable_plan(
        cls,
        voltage_kv: float,
        nominal_frequency_hz: float,
        rated_current_ka: float,
        profile: str,
        type_name: str,
    ):
        database = cls._load_evemtbench_cable_database()
        cable_class = database["classes"].get("20")
        if cable_class is None or not math.isclose(voltage_kv, 20.0):
            raise RuntimeError("voltage_kv must be 20 for underground cables")
        if profile not in database["profiles"]:
            raise RuntimeError(
                "profile must be one of: " + ", ".join(database["profiles"])
            )
        values = cable_class["electrical_profiles"][profile]
        capacitance_factor = float(
            database["powerfactory"]["capacitance_conversion_factor"]
        )
        attributes = {
            "uline": 20.0,
            "sline": rated_current_ka,
            "frnom": nominal_frequency_hz,
            "rline": float(values["r1_ohm_per_km"]),
            "xline": float(values["x1_ohm_per_km"]),
            "cline": float(values["c1_nf_per_km"]) * capacitance_factor,
            "rline0": float(values["r0_ohm_per_km"]),
            "xline0": float(values["x0_ohm_per_km"]),
            "cline0": float(values["c0_nf_per_km"]) * capacitance_factor,
        }
        return "20", cable_class, {
            "name": type_name,
            "catalog_id": database["catalog_id"],
            "source_tables": cable_class["source_tables"],
            "profile": profile,
            "parameters": {
                "nominal_voltage_kv": 20.0,
                "nominal_frequency_hz": nominal_frequency_hz,
                "rated_current_ka": rated_current_ka,
                **values,
            },
            "powerfactory_attributes": attributes,
            "capacitance_conversion": "nF/km to uF/km (multiply by 0.001)",
            "model": database["powerfactory"]["model"],
            "construction_catalog": database["construction"],
        }

    @classmethod
    def list_evemtbench_external_grid_profiles(
        cls,
        voltage_kv: Optional[float] = None,
    ) -> dict[str, Any]:
        """List executable Table 4 profiles without opening PowerFactory."""
        try:
            database = cls._load_evemtbench_external_grid_database()
            selected = []
            if voltage_kv is None:
                selected = list(database["classes"].items())
            else:
                if isinstance(voltage_kv, bool):
                    raise ValueError
                requested = float(voltage_kv)
                selected = [
                    (name, source_class)
                    for name, source_class in database["classes"].items()
                    if any(
                        math.isclose(float(value), requested)
                        for value in source_class["nominal_voltages_kv"]
                    )
                ]
                if not selected:
                    available = sorted(
                        float(value)
                        for source_class in database["classes"].values()
                        for value in source_class["nominal_voltages_kv"]
                    )
                    return {
                        "success": False,
                        "message": "voltage_kv must be one of: "
                        + ", ".join(f"{value:g}" for value in available),
                    }
            results = [
                {
                    "voltage_class": class_name,
                    **source_class,
                }
                for class_name, source_class in selected
            ]
            return {
                "success": True,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "component_type": "external_grid_equivalent",
                "returned_count": len(results),
                "results": results,
                "powerfactory": database["powerfactory"],
            }
        except (TypeError, ValueError):
            return {"success": False, "message": "voltage_kv must be a number"}
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    @classmethod
    def _load_evemtbench_grounding_database(cls):
        """
        Load and check the Table 16 grounding catalogue.

        Outputs:
            - dict: Catalogue with source data, PowerFactory mapping and voltage classes.

        Raises:
            RuntimeError: If the schema, a grounding type or a published interval is invalid.
        """
        with open(cls._evemtbench_grounding_database_file, "r", encoding="utf-8") as o_stream:
            d_database = json.load(o_stream)
        if d_database.get("schema_version") != 1:
            raise RuntimeError("Unsupported EvEMTBench grounding database schema")
        d_classes = d_database.get("classes")
        if not isinstance(d_classes, dict) or not d_classes:
            raise RuntimeError("EvEMTBench grounding database has no voltage classes")
        d_intervals = {
            "solid": ("solid_resistance_ohm",),
            "resistive": ("resistive_resistance_ohm",),
            "resonant": ("coil_tuning_a", "resistive_share_pct"),
        }
        for s_class, d_class in d_classes.items():
            l_types = d_class.get("grounding_types")
            if not l_types or not set(l_types) <= set(d_intervals):
                raise RuntimeError(f"Invalid grounding types for class {s_class}")
            for s_name in (s_name for s_type in l_types for s_name in d_intervals[s_type]):
                d_range = d_class.get(s_name)
                if not isinstance(d_range, dict):
                    raise RuntimeError(f"Missing {s_name} for grounding class {s_class}")
                f_min, f_max = float(d_range["min"]), float(d_range["max"])
                if (not math.isfinite(f_min) or not math.isfinite(f_max) or f_min > f_max
                        or (s_name != "coil_tuning_a" and f_min <= 0)):
                    raise RuntimeError(f"Invalid {s_name} for grounding class {s_class}")
        return d_database

    @classmethod
    def list_evemtbench_grounding_profiles(cls, voltage_kv: Optional[float] = None) -> dict[str, Any]:
        """
        List the Table 16 grounding ranges without opening PowerFactory.

        Inputs:
            - voltage_kv (float or None): Nominal voltage in kV. None lists all classes.

        Outputs:
            - dict: Source data, PowerFactory mapping and the selected voltage classes.
        """
        try:
            d_database = cls._load_evemtbench_grounding_database()
            d_classes = d_database["classes"]
            if voltage_kv is not None:
                if isinstance(voltage_kv, bool):
                    raise ValueError
                f_voltage_kv = float(voltage_kv)
                d_classes = {
                    s_class: d_class for s_class, d_class in d_classes.items()
                    if f_voltage_kv in d_class["nominal_voltages_kv"]
                }
                if not d_classes:
                    return {
                        "success": False,
                        "message": "voltage_kv must be one of: " + ", ".join(d_database["classes"]),
                    }
        except (TypeError, ValueError):
            return {"success": False, "message": "voltage_kv must be a number"}
        except Exception as exc:
            return {"success": False, "message": str(exc)}
        return {
            "success": True,
            "catalog_id": d_database["catalog_id"],
            "source": d_database["source"],
            "affiliation": d_database["affiliation"],
            "component_type": "neutral_grounding",
            "returned_count": len(d_classes),
            "results": [{"voltage_class": s_class, **d_class} for s_class, d_class in d_classes.items()],
            "powerfactory": d_database["powerfactory"],
        }

    @staticmethod
    def _table16_value(d_range, s_label, value):
        """
        Check one explicit grounding value against its published interval.

        Inputs:
            - d_range (dict): Closed interval with min and max.
            - s_label (str): Input name for the error text.
            - value (float): Requested value in the unit of the interval.

        Outputs:
            - float: The accepted value.

        Raises:
            RuntimeError: If the value is not a number inside the interval.
        """
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not d_range["min"] <= value <= d_range["max"]):
            raise RuntimeError(f"{s_label} must be a number in [{d_range['min']:g}, {d_range['max']:g}]")
        return float(value)

    @classmethod
    def _evemtbench_grounding_plan(
        cls,
        f_voltage_kv,
        s_type,
        s_name,
        i_seed,
        capacitive_earth_current_a=None,
        grounding_resistance_ohm=None,
        coil_tuning_a=None,
        resistive_share_pct=None,
    ):
        """
        Resolve one Table 16 grounding and the PowerFactory elements that represent it.

        Inputs:
            - f_voltage_kv (float): Nominal line-line voltage in kV, 20 or 110.
            - s_type (str): solid, resistive or resonant.
            - s_name (str): Name of the neutral earthing element. The other names are derived from it.
            - i_seed (int): Seed for the values that are not given.
            - capacitive_earth_current_a (float or None): I_CE of the galvanic network in A, resonant only.
            - grounding_resistance_ohm (float or None): Explicit resistance, solid and resistive only.
            - coil_tuning_a (float or None): Explicit tuning current in A, resonant only.
            - resistive_share_pct (float or None): Explicit resistive share in percent, resonant only.

        Outputs:
            - tuple: Voltage class and the plan with parameters and elements in creation order.

        Raises:
            RuntimeError: If an input is missing, not applicable or outside Table 16.

        Formula:
            X_coil = 1000 * Vn / (sqrt(3) * (I_CE + I_tuning)), with Vn in kV and currents in A.
            R_parallel = X_coil / (share / 100).

        Notes:
            - Table 16 has its own random stream, so it does not share draws with other components.
        """
        d_database = cls._load_evemtbench_grounding_database()
        s_class, d_class = next(
            ((s_key, d_item) for s_key, d_item in d_database["classes"].items()
             if f_voltage_kv in d_item["nominal_voltages_kv"]),
            (None, None),
        )
        if s_class == "345":
            raise RuntimeError(
                "Table 16 lists 345 kV as solid only and the author script earths the transformer star points. "
                "Use the transformer option star_point_resistance_ohm"
            )
        if d_class is None:
            raise RuntimeError("voltage_kv must be 20 or 110")
        if s_type not in d_class["grounding_types"]:
            raise RuntimeError("grounding_type must be one of: " + ", ".join(d_class["grounding_types"]))

        o_rng = random.Random(f"evemtbench-table16-{i_seed}")

        def draw(s_range):
            return round(o_rng.uniform(d_class[s_range]["min"], d_class[s_range]["max"]), 6)

        f_coil_ohm = None
        if s_type == "resonant":
            if grounding_resistance_ohm is not None:
                raise RuntimeError("grounding_resistance_ohm is not valid for resonant grounding")
            if (isinstance(capacitive_earth_current_a, bool)
                    or not isinstance(capacitive_earth_current_a, (int, float))
                    or not math.isfinite(capacitive_earth_current_a) or capacitive_earth_current_a < 0):
                raise RuntimeError(
                    "Resonant grounding requires capacitive_earth_current_a, the capacitive earth fault current of "
                    "the galvanically connected network in A"
                )
            if (coil_tuning_a is None) != (resistive_share_pct is None):
                raise RuntimeError("Give both coil_tuning_a and resistive_share_pct or neither")
            b_drawn = coil_tuning_a is None
            if b_drawn:
                f_tuning_a, f_share_pct = draw("coil_tuning_a"), draw("resistive_share_pct")
            else:
                f_tuning_a = cls._table16_value(d_class["coil_tuning_a"], "coil_tuning_a", coil_tuning_a)
                f_share_pct = cls._table16_value(
                    d_class["resistive_share_pct"], "resistive_share_pct", resistive_share_pct)
            f_coil_a = float(capacitive_earth_current_a) + f_tuning_a
            if f_coil_a <= 0:
                raise RuntimeError(
                    f"capacitive_earth_current_a plus the tuning current of {f_tuning_a:g} A must be above zero"
                )
            f_coil_ohm = 1000.0 * f_voltage_kv / (math.sqrt(3) * f_coil_a)
            f_resistance_ohm = f_coil_ohm / (f_share_pct / 100.0)
            d_parameters = {
                "capacitive_earth_current_a": float(capacitive_earth_current_a),
                "coil_tuning_a": f_tuning_a,
                "resistive_share_pct": f_share_pct,
                "coil_current_a": f_coil_a,
                "coil_reactance_ohm": f_coil_ohm,
                "parallel_resistance_ohm": f_resistance_ohm,
            }
        else:
            if any(value is not None for value in (capacitive_earth_current_a, coil_tuning_a, resistive_share_pct)):
                raise RuntimeError(
                    "capacitive_earth_current_a, coil_tuning_a and resistive_share_pct are only valid for "
                    "resonant grounding"
                )
            s_range = f"{s_type}_resistance_ohm"
            b_drawn = grounding_resistance_ohm is None
            f_resistance_ohm = draw(s_range) if b_drawn else cls._table16_value(
                d_class[s_range], "grounding_resistance_ohm", grounding_resistance_ohm)
            d_parameters = {"grounding_resistance_ohm": f_resistance_ohm}

        def single_phase_branch(s_role, f_r_ohm, f_x_ohm):
            # A zero voltage source is a plain series impedance from the neutral terminal to earth.
            return {
                "role": s_role,
                "class_name": "ElmVac",
                "name": f"{s_name} {s_role.capitalize()}",
                "structural_attributes": {"Unom": f_voltage_kv, "nphase": 1, "usetp": 0.0},
                "attributes": {"R1": f_r_ohm, "X1": f_x_ohm},
                "required_native_state": {"itype": 0},
            }

        l_elements = [
            {
                "role": "neutral_terminal",
                "class_name": "ElmTerm",
                "name": f"{s_name} Neutral",
                "attributes": {"phtech": 8, "uknom": f_voltage_kv},
            },
            single_phase_branch("resistor", f_resistance_ohm, 0.0),
        ]
        if f_coil_ohm is not None:
            l_elements.append(single_phase_branch("coil", 0.0, f_coil_ohm))
        l_elements.append({
            "role": "neutral_earthing_element",
            "class_name": "ElmNec",
            "name": s_name,
            "structural_attributes": {"Unom": f_voltage_kv, "Curn": 1.0, "iintgnd": 2},
            "attributes": {},
            # PowerFactory opens the internal star point itself when iintgnd is 2.
            "required_native_state": {"cgnd": 1, "R0": 0.0, "X0": 0.0},
        })
        return s_class, {
            "name": s_name,
            "catalog_id": d_database["catalog_id"],
            "source_tables": d_database["source"]["tables"],
            "grounding_type": s_type,
            "parameters": {"nominal_voltage_kv": f_voltage_kv, **d_parameters},
            "sampling": ("Seeded uniform draws from a separate Table 16 stream" if b_drawn
                         else "Explicit values inside the Table 16 intervals"),
            "powerfactory_elements": l_elements,
            "limitations": [
                "FT-66 passed 32 readbacks, load flows and earth faults at the ends of the Table 16 ranges, and "
                "eight EMT earth faults with the values of the creator.",
                "The coil is linear and fixed. Coil saturation and automatic coil control are outside scope.",
                "PowerFactory may not report the area as compensated, because the coil is a separate element.",
            ],
        }

    @classmethod
    def _other_star_points(cls, app, f_voltage_kv):
        """
        Find elements at one voltage level that may earth the network besides the planned grounding.

        Inputs:
            - app (object): PowerFactory application.
            - f_voltage_kv (float): Nominal voltage of the planned grounding in kV.

        Outputs:
            - tuple: Earthed star points of ElmTr2 and ElmNec, and elements whose earthing was not read.

        Notes:
            - The search covers all active grids at this nominal voltage. It does not trace whether an
              element is galvanically connected, so it can list more than the network of the busbar.
            - Elements out of service are listed too, because they can be switched on later.
        """
        l_earthed, l_unread = [], []

        def at_voltage(o_element, s_connection):
            o_cubicle = o_element.GetAttribute(s_connection)
            return o_cubicle is not None and math.isclose(
                float(o_cubicle.GetParent().GetAttribute("uknom")), f_voltage_kv, rel_tol=1e-9, abs_tol=1e-6)

        def note(l_target, o_element, s_side):
            l_target.append({
                "element": o_element.GetFullName(),
                "side": s_side,
                "out_of_service": bool(o_element.GetAttribute("outserv")),
            })

        for o_transformer in app.GetCalcRelevantObjects("*.ElmTr2") or []:
            for s_side, s_suffix, s_connection in (
                ("high_voltage", "h", "bushv"), ("low_voltage", "l", "buslv"),
            ):
                if not at_voltage(o_transformer, s_connection):
                    continue
                o_type = o_transformer.GetAttribute("typ_id")
                if o_type is None:
                    note(l_unread, o_transformer, s_side)
                elif str(o_type.GetAttribute(f"tr2cn_{s_suffix}")).upper() in ("YN", "ZN"):
                    if o_transformer.GetAttribute(f"cgnd_{s_suffix}") == 0:
                        note(l_earthed, o_transformer, s_side)
                    elif o_transformer.GetAttribute("neutConfig") != 0:
                        # The star point may be earthed outside the transformer through its neutral conductor.
                        note(l_unread, o_transformer, s_side)
        for o_nec in app.GetCalcRelevantObjects("*.ElmNec") or []:
            if at_voltage(o_nec, "bus1") and (
                    o_nec.GetAttribute("cgnd") == 0 or o_nec.GetAttribute("iintgnd") == 2):
                note(l_earthed, o_nec, "star_point")
        for s_class, t_connections in (
            ("ElmXnet", ("bus1",)), ("ElmSym", ("bus1",)), ("ElmGenstat", ("bus1",)),
            ("ElmTr3", ("bushv", "busmv", "buslv")),
        ):
            for o_element in app.GetCalcRelevantObjects(f"*.{s_class}") or []:
                for s_connection in t_connections:
                    if at_voltage(o_element, s_connection):
                        note(l_unread, o_element, s_connection)
        return tuple(sorted(l_items, key=lambda d_item: (d_item["element"], d_item["side"]))
                     for l_items in (l_earthed, l_unread))

    @classmethod
    def _evemtbench_external_grid_plan(
        cls,
        voltage_kv: float,
        external_grid_name: str,
        seed: int,
    ):
        database = cls._load_evemtbench_external_grid_database()
        class_name, source_class = next(
            (
                (name, value)
                for name, value in database["classes"].items()
                if any(
                    math.isclose(float(candidate), voltage_kv)
                    for candidate in value["nominal_voltages_kv"]
                )
            ),
            (None, None),
        )
        if source_class is None:
            available = sorted(
                float(value)
                for value in (
                    candidate
                    for item in database["classes"].values()
                    for candidate in item["nominal_voltages_kv"]
                )
            )
            raise RuntimeError(
                "voltage_kv must be one of: "
                + ", ".join(f"{value:g}" for value in available)
            )
        rng = random.Random(seed)

        def sampled(parameter):
            interval = source_class[parameter]
            return round(
                rng.uniform(float(interval["min"]), float(interval["max"])),
                6,
            )

        parameters = {
            "nominal_voltage_kv": voltage_kv,
            "short_circuit_power_mva": sampled(
                "short_circuit_power_mva"
            ),
            "positive_sequence_r_x": sampled("positive_sequence_r_x"),
            "x0_x1": sampled("x0_x1"),
            "zero_sequence_r_x": sampled("zero_sequence_r_x"),
            "voltage_setpoint_pu": sampled("voltage_setpoint_pu"),
            "initial_phase_angle_deg": sampled("initial_phase_angle_deg"),
        }
        attributes = {
            "bustp": "SL",
            "snss": parameters["short_circuit_power_mva"],
            "rntxn": parameters["positive_sequence_r_x"],
            "x0tx1": parameters["x0_x1"],
            "r0tx0": parameters["zero_sequence_r_x"],
            "usetp": parameters["voltage_setpoint_pu"],
            "phiini": parameters["initial_phase_angle_deg"],
        }
        return class_name, {
            "name": external_grid_name,
            "catalog_id": database["catalog_id"],
            "source_tables": database["source"]["tables"],
            "voltage_class": class_name,
            "seed": seed,
            "parameters": parameters,
            "powerfactory_attributes": attributes,
            "model": database["powerfactory"]["model"],
        }

    @classmethod
    def list_evemtbench_load_profiles(
        cls,
        voltage_kv: Optional[float] = None,
    ) -> dict[str, Any]:
        """List executable Table 5 load-power profiles."""
        try:
            database = cls._load_evemtbench_load_database()
            classes = database["classes"]
            if voltage_kv is None:
                selected = classes.items()
            else:
                if isinstance(voltage_kv, bool):
                    raise ValueError
                requested = float(voltage_kv)
                selected = [
                    (name, profile)
                    for name, profile in classes.items()
                    if math.isclose(
                        float(profile["nominal_voltage_kv"]),
                        requested,
                    )
                ]
                if not selected:
                    return {
                        "success": False,
                        "message": "voltage_kv must be one of: "
                        + ", ".join(classes),
                    }
            results = [
                {"voltage_class": name, **profile}
                for name, profile in selected
            ]
            return {
                "success": True,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "component_type": "balanced_load",
                "returned_count": len(results),
                "results": results,
                "twenty_kv_power_factor": database[
                    "twenty_kv_power_factor"
                ],
                "powerfactory": database["powerfactory"],
                "catalog_only": database["catalog_only"],
            }
        except (TypeError, ValueError):
            return {"success": False, "message": "voltage_kv must be a number"}
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    @classmethod
    def list_evemtbench_synchronous_machine_profiles(
        cls,
        machine_type: str = "",
    ) -> dict[str, Any]:
        """List captured Table 13 profiles without opening PowerFactory."""
        try:
            database = cls._load_evemtbench_synchronous_machine_database()
            requested = str(machine_type or "").strip().lower()
            classes = database["classes"]
            if requested and requested not in classes:
                return {
                    "success": False,
                    "message": "machine_type must be one of: "
                    + ", ".join(classes),
                }
            selected = (
                [(requested, classes[requested])]
                if requested
                else classes.items()
            )
            return {
                "success": True,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "component_type": "synchronous_machine",
                "returned_count": len(selected),
                "rated_voltage_rule": database["rated_voltage_rule"],
                "results": [
                    {"machine_type": name, **profile}
                    for name, profile in selected
                ],
                "powerfactory": database["powerfactory"],
            }
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    @classmethod
    def _evemtbench_synchronous_machine_plan(
        cls,
        machine_type: str,
        rated_power_mva: float,
        type_name: str,
        seed: int,
    ):
        database = cls._load_evemtbench_synchronous_machine_database()
        if machine_type != "round_rotor":
            if machine_type == "salient_pole":
                raise RuntimeError(
                    "salient_pole is catalog-only because Table 13 does not "
                    "provide xq transient data"
                )
            raise RuntimeError(
                "machine_type must be one of: round_rotor"
            )

        profile = database["classes"][machine_type]
        power_range = profile["rated_apparent_power_mva"]
        if not (
            float(power_range["min"])
            <= rated_power_mva
            <= float(power_range["max"])
        ):
            raise RuntimeError(
                "rated_power_mva must be between "
                f"{power_range['min']:g} and {power_range['max']:g} "
                "for round_rotor"
            )

        rated_voltage = next(
            float(rule["rated_voltage_kv"])
            for rule in database["rated_voltage_rule"]
            if rule["maximum_rated_power_mva"] is None
            or rated_power_mva
            <= float(rule["maximum_rated_power_mva"])
        )
        parameters = profile["parameters"]
        rng = random.Random(seed)

        def sampled(spec, lower=None, upper=None):
            minimum = float(spec["min"] if lower is None else lower)
            maximum = float(spec["max"] if upper is None else upper)
            if minimum > maximum:
                raise RuntimeError(
                    "Table 13 dependency constraints produced an empty "
                    "sampling interval"
                )
            return round(rng.uniform(minimum, maximum), 6)

        xdss = sampled(parameters["xd_subtransient_pu"])
        xqss_multiplier = sampled(
            parameters[
                "xq_subtransient_multiplier_of_xd_subtransient"
            ]
        )
        xqss = round(xdss * xqss_multiplier, 6)
        xds_spec = parameters["xd_transient_pu"]
        xds = sampled(
            xds_spec,
            max(
                float(xds_spec["min"]),
                float(xds_spec["minimum_multiplier_of_xd_subtransient"])
                * xdss,
                1.01 * xqss,
            ),
            float(xds_spec["max"]),
        )
        xqs_spec = parameters[
            "xq_transient_multiplier_of_xd_transient"
        ]
        xqs = sampled(
            xqs_spec,
            max(
                float(xqs_spec["min"]) * xds,
                float(xqs_spec["minimum_multiplier_of_xq_subtransient"])
                * xqss,
            ),
            float(xqs_spec["max"]) * xds,
        )
        xd_spec = parameters["xd_synchronous_pu"]
        xd = sampled(
            xd_spec,
            max(
                float(xd_spec["min"]),
                float(xd_spec["minimum_multiplier_of_xd_transient"])
                * xds,
            ),
            float(xd_spec["max"]),
        )
        xq_spec = parameters[
            "xq_synchronous_multiplier_of_xd_synchronous"
        ]
        xq = sampled(
            xq_spec,
            max(
                float(xq_spec["min"]) * xd,
                float(xq_spec["minimum_multiplier_of_xq_transient"])
                * xqs,
            ),
            float(xq_spec["max"]) * xd,
        )
        sg10 = sampled(parameters["saturation_factor_1_0_pu"])
        sg12_spec = parameters["saturation_factor_1_2_pu"]
        sg12 = sampled(
            sg12_spec,
            max(float(sg12_spec["min"]), sg10),
            float(sg12_spec["max"]),
        )
        xl_spec = parameters["leakage_reactance_pu"]
        xl = sampled(
            xl_spec,
            float(xl_spec["min"]),
            min(0.333, xdss, xqss),
        )
        x2_multiplier = sampled(
            parameters[
                "negative_sequence_reactance_multiplier_of_xd_subtransient"
            ]
        )
        source_parameters = {
            "rated_apparent_power_mva": rated_power_mva,
            "rated_voltage_kv": rated_voltage,
            "rated_power_factor": sampled(profile["rated_power_factor"]),
            "stator_resistance_pu": sampled(
                parameters["stator_resistance_pu"]
            ),
            "leakage_reactance_pu": xl,
            "xd_synchronous_pu": xd,
            "xq_synchronous_pu": xq,
            "xd_transient_pu": xds,
            "xq_transient_pu": xqs,
            "xd_subtransient_pu": xdss,
            "xq_subtransient_pu": xqss,
            "td_transient_s": sampled(parameters["td_transient_s"]),
            "tq_transient_s": sampled(parameters["tq_transient_s"]),
            "td_subtransient_s": sampled(
                parameters["td_subtransient_s"]
            ),
            "tq_subtransient_s": sampled(
                parameters["tq_subtransient_s"]
            ),
            "zero_sequence_reactance_pu": sampled(
                parameters["zero_sequence_reactance_pu"]
            ),
            "zero_sequence_resistance_pu": float(
                parameters["zero_sequence_resistance_pu"]["value"]
            ),
            "negative_sequence_reactance_pu": round(
                xdss * x2_multiplier,
                6,
            ),
            "negative_sequence_resistance_pu": sampled(
                parameters["negative_sequence_resistance_pu"]
            ),
            "acceleration_time_constant_s": sampled(
                parameters["acceleration_time_constant_s"]
            ),
            "saturation_mode": int(
                parameters["saturation_mode"]["value"]
            ),
            "saturation_factor_1_0_pu": sg10,
            "saturation_factor_1_2_pu": sg12,
            "reactive_power_max_pu": float(
                parameters["reactive_power_max_pu"]["value"]
            ),
            "reactive_power_min_pu": float(
                parameters["reactive_power_min_pu"]["value"]
            ),
        }
        mapped = database["powerfactory"]["mapped_attributes"]
        time_constant_inputs = {
            "td_transient_s": (
                source_parameters["td_transient_s"] * xd / xds
            ),
            "tq_transient_s": (
                source_parameters["tq_transient_s"] * xq / xqs
            ),
            "td_subtransient_s": (
                source_parameters["td_subtransient_s"] * xds / xdss
            ),
            "tq_subtransient_s": (
                source_parameters["tq_subtransient_s"] * xqs / xqss
            ),
        }
        attributes = {
            "iturbo": database["powerfactory"]["rotor_mode"][machine_type],
            **{
                mapped[name]: time_constant_inputs.get(name, value)
                for name, value in source_parameters.items()
            },
        }
        return {
            "name": type_name,
            "catalog_id": database["catalog_id"],
            "source_tables": database["source"]["tables"],
            "machine_type": machine_type,
            "seed": seed,
            "parameters": source_parameters,
            "powerfactory_attributes": attributes,
            "powerfactory_derived_attributes": {
                "tds": source_parameters["td_transient_s"],
                "tqs": source_parameters["tq_transient_s"],
                "tdss": source_parameters["td_subtransient_s"],
                "tqss": source_parameters["tq_subtransient_s"],
            },
        }

    @classmethod
    def _evemtbench_load_plan(
        cls,
        voltage_kv: float,
        load_name: str,
        seed: int,
        load_model: str = "constant_power",
    ):
        if load_model == "zip_rms" and voltage_kv != 20.0:
            raise RuntimeError("zip_rms supports only 20 kV loads on a 50 Hz grid")
        database = cls._load_evemtbench_load_database()
        class_name, profile = next(
            (
                (name, value)
                for name, value in database["classes"].items()
                if math.isclose(
                    float(value["nominal_voltage_kv"]),
                    voltage_kv,
                )
            ),
            (None, None),
        )
        if profile is None:
            raise RuntimeError(
                "voltage_kv must be one of: "
                + ", ".join(database["classes"])
            )
        rng = random.Random(seed)

        def sampled(interval):
            return rng.uniform(
                float(interval["min"]),
                float(interval["max"]),
            )

        if voltage_kv == 20.0:
            apparent_power = sampled(profile["apparent_power_mva"])
            power_factor = database["twenty_kv_power_factor"]
            capacitive_angle = -math.acos(
                float(power_factor["capacitive_min"])
            )
            inductive_angle = math.acos(
                float(power_factor["inductive_min"])
            )
            angle = rng.uniform(capacitive_angle, inductive_angle)
            active_power = apparent_power * math.cos(angle)
            reactive_power = apparent_power * math.sin(angle)
            source_parameters = {
                "apparent_power_mva": round(apparent_power, 6),
                "power_factor": round(math.cos(angle), 6),
                "power_factor_mode": (
                    "inductive" if angle >= 0 else "capacitive"
                ),
                "reactive_power_angle_deg": round(
                    math.degrees(angle),
                    6,
                ),
            }
        else:
            active_power = sampled(profile["active_power_mw"])
            reactive_power = sampled(profile["reactive_power_mvar"])
            source_parameters = {}

        active_power = round(active_power, 6)
        reactive_power = round(reactive_power, 6)
        item = {
            "name": load_name,
            "catalog_id": database["catalog_id"],
            "source_tables": database["source"]["tables"],
            "voltage_class": class_name,
            "seed": seed,
            "parameters": {
                "nominal_voltage_kv": voltage_kv,
                "active_power_mw": active_power,
                "reactive_power_mvar": reactive_power,
                **source_parameters,
            },
            "powerfactory_attributes": {
                "plini": active_power,
                "qlini": reactive_power,
            },
            "model": database["powerfactory"]["model"],
            "load_model": load_model,
            "catalog_only": database["catalog_only"],
        }

        if load_model in ("zip", "zip_rms"):
            # A separate stream keeps the existing seeded P/Q samples unchanged.
            zip_rng = random.Random(f"evemtbench-load-zip:{seed}")
            specs = database["catalog_only"]["load_model_coefficients"]
            coefficients = {}
            for prefix in ("kP", "kQ"):
                bounds = []
                for term in ("Z", "I", "P"):
                    spec = specs[f"{prefix}_{term}"]
                    lo, hi = spec["min"], spec["max"]
                    if (isinstance(lo, bool) or isinstance(hi, bool)
                            or not math.isfinite(float(lo)) or not math.isfinite(float(hi))
                            or float(lo) > float(hi)):
                        raise RuntimeError("Invalid ZIP coefficient interval")
                    bounds.append((float(lo), float(hi)))
                (zmin, zmax), (imin, imax), (pmin, pmax) = bounds
                lower, upper = max(zmin, 1 - imax - pmax), min(zmax, 1 - imin - pmin)
                if lower > upper:
                    raise RuntimeError("ZIP coefficient constraints have no feasible solution")
                z = zip_rng.uniform(lower, upper)
                ilower, iupper = max(imin, 1 - z - pmax), min(imax, 1 - z - pmin)
                if ilower > iupper:
                    raise RuntimeError("ZIP current coefficient interval is empty")
                current = zip_rng.uniform(ilower, iupper)
                power = 1 - z - current
                coefficients.update({f"{prefix}_Z": z, f"{prefix}_I": current,
                                     f"{prefix}_P": power})
            mapping = database["powerfactory"]["zip_model"]
            item.update({
                "model": "balanced voltage-dependent ZIP load (load flow only)",
                "zip_coefficients": coefficients,
                "type_attributes": {
                    **mapping["exponents"],
                    **{attribute: coefficients[source]
                       for source, attribute in mapping["writable_coefficients"].items()},
                },
                "derived_type_attributes": {
                    attribute: coefficients[source]
                    for source, attribute in mapping["derived_coefficients"].items()
                },
                "sampling_method": "sequential uniform feasible Z and conditional I; P = 1 - Z - I",
                "limitations": [
                    "Enable Consider Voltage Dependency of Loads in ComLdf to apply ZIP behavior.",
                    "No load-flow command settings are changed by this creator.",
                    "FT-35 observed constant-impedance RMS response for the tested legacy zip type, not ZIP; use restricted zip_rms for RMS ZIP. EMT is unvalidated.",
                ],
            })
            if load_model == "zip_rms":
                rms = database["powerfactory"]["rms_zip_model"]
                item["type_attributes"].update(rms["type_attributes"])
                item["model"] = "balanced ZIP load with explicit zero-time-constant RMS voltage dependence"
                item["rms_configuration"] = rms
                item["limitations"] = [
                    "Enable Consider Voltage Dependency of Loads in ComLdf for ZIP load flow; no commands are changed.",
                    "Restricted to 20 kV loads on a 50 Hz grid; balanced RMS settled voltage response only.",
                    "RMS settings are explicit diagnostic choices, not paper-derived dynamic parameters.",
                    "FT-37 passed six sampled ZIP cases covering inductive/capacitive Q and six constant-power controls; not the full sampled domain.",
                    "Integrated zip_rms creation/readback passed in FT-36; no simulation was run on that load.",
                    "FT-38 passed unified-creator creation through actual-load RMS response for seeds 0 (inductive) and 4 (capacitive), with restoration and cleanup.",
                    "Transient recovery dynamics, nonzero time constants, frequency response, other voltages/frequencies, unbalanced RMS, EMT and server run_rms_simulation are unvalidated.",
                ]
        return class_name, item

    @classmethod
    def list_evemtbench_transformer_profiles(
        cls,
        voltage_class: str = "",
        rated_power_mva: Optional[float] = None,
    ) -> dict[str, Any]:
        """List the executable transformer catalog without opening PowerFactory."""
        try:
            database = cls._load_evemtbench_database()
            requested_class = str(voltage_class or "").strip()
            classes = database["classes"]
            if requested_class and requested_class not in classes:
                return {
                    "success": False,
                    "message": "voltage_class must be one of: "
                    + ", ".join(classes),
                }

            if rated_power_mva is not None:
                if not requested_class:
                    return {
                        "success": False,
                        "message": (
                            "voltage_class is required when rated_power_mva "
                            "is provided"
                        ),
                    }
                if isinstance(rated_power_mva, bool):
                    return {
                        "success": False,
                        "message": "rated_power_mva must be a number",
                    }
                requested_rating = float(rated_power_mva)
            else:
                requested_rating = None

            selected = (
                {requested_class: classes[requested_class]}
                if requested_class
                else classes
            )
            results = []
            for class_name, transformer_class in selected.items():
                ratings = transformer_class["ratings"]
                if requested_rating is not None:
                    ratings = [
                        rating
                        for rating in ratings
                        if math.isclose(
                            float(rating["rated_power_mva"]),
                            requested_rating,
                        )
                    ]
                    if not ratings:
                        available = ", ".join(
                            str(item["rated_power_mva"])
                            for item in transformer_class["ratings"]
                        )
                        return {
                            "success": False,
                            "message": (
                                "rated_power_mva must be one of: " + available
                            ),
                        }
                results.append({
                    "voltage_class": class_name,
                    "high_voltage_kv": transformer_class["high_voltage_kv"],
                    "low_voltage_kv": transformer_class["low_voltage_kv"],
                    "ratings": ratings,
                    "zero_sequence_rules": transformer_class[
                        "zero_sequence_rules"
                    ],
                })
            return {
                "success": True,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "component_type": "two_winding_transformer",
                "nominal_frequencies_hz": database["sampling"][
                    "nominal_frequencies_hz"
                ],
                "returned_count": len(results),
                "results": results,
                "vector_groups": database["vector_groups"],
                "saturation": database["saturation"],
                "table10_midpoint_creation": database["powerfactory"].get("table10_midpoint_creation", {}),
                "table10_table12_extension": database["powerfactory"].get("table10_table12_extension", {}),
                "star_point_resistance": cls._load_evemtbench_grounding_database()["powerfactory"][
                    "transformer_star_point"],
                "partial_table_10_mapping": database["powerfactory"].get("partial_table_10_mapping", {}),
                "partial_table_12_mapping": database["powerfactory"].get("partial_table_12_mapping", {}),
                "restricted_block_creation": database.get("restricted_block_creation", {}),
                "restricted_yzn_creation": database["powerfactory"]["restricted_yzn_creation"],
                "restricted_ynyn_author_creation": database["powerfactory"].get("restricted_ynyn_author_creation", {}),
                "restricted_ynyn_physical_delta_creation": database["powerfactory"].get("restricted_ynyn_physical_delta_creation", {}),
                "unmapped_source_tables": database["powerfactory"][
                    "unmapped_source_tables"
                ],
                "catalog_only": database["catalog_only"],
            }
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    @staticmethod
    def _block_generator_voltage(generator_rated_power_mva):
        value = generator_rated_power_mva
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or not 0 < value <= 1200):
            raise RuntimeError("Block requires explicit finite generator_rated_power_mva in (0, 1200]")
        return next(v for upper, v in ((40, 6.3), (200, 10.5), (800, 21), (1200, 27)) if value <= upper)

    @staticmethod
    def _table10_rule(rules, voltage_class, rated_power_mva, vector_group, clock_number,
                      limb_count, delta_sampling_branch, high_voltage_kv=None, b_redirect=True):
        """
        Resolve one published Table 10 row for the table10_midpoint and table10_sampled modes.

        Inputs:
            - rules (list): Numerical rules for the requested voltage class.
            - voltage_class (str), rated_power_mva (float): Transformer class and nameplate MVA.
            - vector_group (str), clock_number (int): Winding connection and clock.
            - limb_count (int or None), delta_sampling_branch (bool or None): Explicit row selectors.
            - high_voltage_kv (float or None): Block HV level, used by the Block rating bands.
            - b_redirect (bool): Send a point that an earlier validated mode covers to that mode.

        Outputs:
            - dict: The unique applicable catalogue rule.

        Raises:
            RuntimeError: If the selections are unsupported, missing or already covered.
        """
        t_connection = (vector_group, clock_number)
        if voltage_class != "380/110" and delta_sampling_branch is not None:
            raise RuntimeError("delta_sampling_branch is only valid for 380/110 kV YNyn0")
        if voltage_class in ("20/0.4", "345/25", "Block") and limb_count is not None:
            raise RuntimeError("Do not supply limb_count for 20/0.4, 345/25 kV or Block")
        if voltage_class == "20/0.4" and t_connection in (("Dyn", 5), ("Yzn", 5)):
            if b_redirect and vector_group == "Dyn" and rated_power_mva == 0.4:
                raise RuntimeError("Use dyn5_equivalent for 0.4 MVA Dyn5")
            d_when = {"vector_group": vector_group}
        elif voltage_class in ("345/25", "Block") and t_connection in (("YNd", 5), ("YNd", 11)):
            if b_redirect and voltage_class == "Block" and clock_number == 11:
                raise RuntimeError("Use block_ynd11_equivalent for YNd11 Block")
            # These classes take the limb count from the rating band, and Block also from the HV level.
            l_matches = []
            for d_rule in rules:
                d_rating = d_rule["when"]["rated_power_mva"]
                if (
                    d_rule["when"].get("high_voltage_kv", high_voltage_kv) == high_voltage_kv
                    and d_rating.get("min", 0) <= rated_power_mva <= d_rating.get("max", math.inf)
                    and d_rating.get("gt", 0) < rated_power_mva < d_rating.get("lt", math.inf)
                ):
                    l_matches.append(d_rule)
            if len(l_matches) != 1:
                raise RuntimeError(f"Expected one {voltage_class} Table 10 rating band")
            return l_matches[0]
        elif voltage_class in ("110/20", "110/11") and t_connection in (("YNd", 5), ("YNd", 11)):
            if type(limb_count) is not int or limb_count not in (3, 5):
                raise RuntimeError("Specify limb_count=3 or 5 for 110/20 and 110/11 kV")
            if b_redirect and voltage_class == "110/20" and limb_count == 3 and clock_number == 11:
                s_existing = {20.: "ynd11_equivalent", 25.: "ynd11_25_equivalent"}.get(rated_power_mva)
                if s_existing:
                    raise RuntimeError(f"Use {s_existing} for this three-limb 110/20 kV rating")
            d_when = {"limb_count": limb_count}
        elif voltage_class == "380/110" and t_connection == ("YNyn", 0):
            if type(limb_count) is not int or limb_count not in (3, 5):
                raise RuntimeError("Specify limb_count=3 or 5 for 380/110 kV")
            if type(delta_sampling_branch) is not bool:
                raise RuntimeError("Specify delta_sampling_branch as true or false for 380/110 kV")
            d_when = {"limb_count": limb_count, "internal_delta": delta_sampling_branch}
        else:
            raise RuntimeError(
                "Table 10 modes support only the advertised Dyn5, Yzn5, YNd5, YNd11 and YNyn0 classes"
            )
        l_matches = [d_rule for d_rule in rules if d_rule["when"] == d_when]
        if len(l_matches) != 1:
            raise RuntimeError("Expected one applicable Table 10 rule")
        return l_matches[0]

    @staticmethod
    def _table12_point(source, seed, psi0_pu, xmair_factor_of_uk):
        """
        Resolve one Table 12 saturation point, given explicitly or drawn from the seed.

        Inputs:
            - source (dict): Table 12 intervals of the transformer catalogue.
            - seed (int): Request seed, used only when both values are omitted.
            - psi0_pu (float or None): Knee flux linkage in per unit.
            - xmair_factor_of_uk (float or None): Air-core reactance as a multiple of uk.

        Outputs:
            - tuple: Knee flux in per unit, air-core factor and a bool that is true for a drawn point.

        Raises:
            RuntimeError: If one value is missing or lies outside the published interval.

        Notes:
            - random stream (random.Random): Separate from the nameplate and Table 10 streams, so
              enabling saturation changes no other sampled value.
        """
        d_psi0, d_factor = source["flux_linkage_pu"], source["air_core_reactance_multiplier_of_uk"]
        if psi0_pu is None and xmair_factor_of_uk is None:
            o_rng = random.Random(f"evemtbench-table12-{seed}")
            return (round(o_rng.uniform(d_psi0["min"], d_psi0["max"]), 6),
                    round(o_rng.uniform(d_factor["min"], d_factor["max"]), 6), True)
        for s_label, f_value, d_range in (
            ("saturation_psi0_pu", psi0_pu, d_psi0),
            ("saturation_xmair_factor_of_uk", xmair_factor_of_uk, d_factor),
        ):
            if (isinstance(f_value, bool) or not isinstance(f_value, (int, float))
                    or not d_range["min"] <= f_value <= d_range["max"]):
                raise RuntimeError(
                    f"Table 12 saturation requires both saturation inputs or neither, with {s_label} "
                    f"in [{d_range['min']}, {d_range['max']}]"
                )
        return float(psi0_pu), float(xmair_factor_of_uk), False

    @staticmethod
    def _author_saturation_table(source, xmlin_pu, xmair_pu, psi0_pu, ksat):
        """
        Build the table of peak current and peak flux that the author script writes.

        Inputs:
            - source (dict): Table recipe of the transformer catalogue.
            - xmlin_pu (float): Linear magnetising reactance in per unit.
            - xmair_pu (float): Air-core reactance in per unit.
            - psi0_pu (float): Knee flux linkage in per unit.
            - ksat (int): Saturation exponent.

        Outputs:
            - tuple: Lists of the magnetising current and the flux, both in per unit.

        Formula:
            knee = (ksat + 1) / ksat * psi0
            i = psi / xmlin * (1 + (xmlin / xmair - 1) / (ksat + 1) * (psi / knee)^ksat) up to the knee
            i = i(knee) + (psi - knee) / xmair above the knee

        Notes:
            - linear part (text): The first two points are zero and the linear limit of Equation 4. PowerFactory
              connects the linear limit and the first polynomial point with a straight line.
        """
        d_flux = source["polynomial_flux_pu"]
        f_knee_pu = (ksat + 1) / ksat * psi0_pu
        f_slope = (xmlin_pu / xmair_pu - 1) / (ksat + 1)
        l_flux_pu = [0.0, source["linear_limit_flux_pu"]]
        l_current_pu = [f_flux_pu / xmlin_pu for f_flux_pu in l_flux_pu]
        for i_point in range(d_flux["points"]):
            f_flux_pu = round(
                d_flux["min"] + i_point * (d_flux["max"] - d_flux["min"]) / (d_flux["points"] - 1), 6)
            f_below_pu = min(f_flux_pu, f_knee_pu)
            l_flux_pu.append(f_flux_pu)
            l_current_pu.append(f_below_pu / xmlin_pu * (1 + f_slope * (f_below_pu / f_knee_pu) ** ksat)
                                + (f_flux_pu - f_below_pu) / xmair_pu)
        return l_current_pu, l_flux_pu

    @classmethod
    def _table16_star_point(cls, d_vector, f_high_kv, f_low_kv, f_resistance_ohm):
        """
        Resolve the transformer star point that takes a Table 16 solid grounding resistance.

        Inputs:
            - d_vector (dict): Winding connections of the vector group.
            - f_high_kv (float): Rated high-side voltage in kV.
            - f_low_kv (float): Rated low-side voltage in kV.
            - f_resistance_ohm (float): Requested resistance in ohm.

        Outputs:
            - dict: Resistance, side, nominal voltage and the PowerFactory attribute.

        Raises:
            RuntimeError: If no 110 or 345 kV star point exists or the value is outside Table 16.
        """
        for s_side, s_suffix, f_voltage_kv in (("high_voltage", "h", f_high_kv), ("low_voltage", "l", f_low_kv)):
            s_connection = d_vector["high_winding_connection" if s_suffix == "h" else "low_winding_connection"]
            if f_voltage_kv in (110.0, 345.0) and s_connection == "YN":
                d_class = cls._load_evemtbench_grounding_database()["classes"][f"{f_voltage_kv:g}"]
                return {
                    "source_table": 16,
                    "resistance_ohm": cls._table16_value(
                        d_class["solid_resistance_ohm"], "star_point_resistance_ohm", f_resistance_ohm),
                    "side": s_side,
                    "nominal_voltage_kv": f_voltage_kv,
                    "powerfactory_attribute": f"re0tr_{s_suffix}",
                }
        raise RuntimeError("star_point_resistance_ohm requires a 110 or 345 kV YN winding")

    @classmethod
    def _evemtbench_transformer_plan(
        cls,
        voltage_class: str,
        rated_power_mva: float,
        nominal_frequency_hz: float,
        vector_group: str,
        clock_number: int,
        type_name: str,
        seed: int,
        zero_sequence_model: str = "unchanged",
        r0_r1_ratio: Optional[float] = None,
        x0_x1_ratio: Optional[float] = None,
        saturation_model: str = "unchanged",
        generator_rated_power_mva: Optional[float] = None,
        high_voltage_kv: Optional[float] = None,
        physical_delta_control: Optional[str] = None,
        yzn_profile: Optional[str] = None,
        saturation_psi0_pu: Optional[float] = None,
        saturation_xmair_factor_of_uk: Optional[float] = None,
        limb_count: Optional[int] = None,
        delta_sampling_branch: Optional[bool] = None,
        star_point_resistance_ohm: Optional[float] = None,
    ):
        b_table10_sampled = zero_sequence_model == "table10_sampled"
        b_table10 = b_table10_sampled or zero_sequence_model == "table10_midpoint"
        b_author_table = saturation_model == "table12_author_table"
        b_table12 = b_author_table or saturation_model == "table12_polynomial"
        if not b_table10 and (limb_count is not None or delta_sampling_branch is not None):
            raise RuntimeError("limb_count and delta_sampling_branch require table10_midpoint or table10_sampled")
        if not b_table10 and star_point_resistance_ohm is not None:
            raise RuntimeError("star_point_resistance_ohm requires table10_midpoint or table10_sampled")
        if b_table12 and not b_table10:
            raise RuntimeError(
                f"{saturation_model} requires zero_sequence_model=table10_midpoint or table10_sampled")
        yzn = zero_sequence_model == "yzn_ft60"
        if yzn:
            if ((voltage_class, vector_group, clock_number, seed) != ("20/0.4", "Yzn", 5, 0)
                    or saturation_model != "unchanged" or r0_r1_ratio is not None
                    or x0_x1_ratio is not None):
                raise RuntimeError("yzn_ft60 requires 20/0.4 kV Yzn5, seed=0, unchanged saturation and no ratio overrides")
        elif yzn_profile is not None:
            raise RuntimeError("yzn_profile requires zero_sequence_model=yzn_ft60")
        b_block_zero = zero_sequence_model == "block_ynd11_equivalent"
        if b_block_zero and voltage_class != "Block":
            raise RuntimeError("block_ynd11_equivalent is only valid for Block")
        block_selection = None
        if voltage_class != "Block" and (generator_rated_power_mva is not None or high_voltage_kv is not None):
            raise RuntimeError("generator_rated_power_mva and high_voltage_kv are only valid for Block")
        if voltage_class == "Block":
            lv = cls._block_generator_voltage(generator_rated_power_mva)
            if (isinstance(high_voltage_kv, bool) or not isinstance(high_voltage_kv, (int, float))
                    or high_voltage_kv not in (110., 345.)):
                raise RuntimeError("Block requires explicit high_voltage_kv=110 or 345")
            b_legacy_block = rated_power_mva in (40., 200., 800., 1200.)
            expected_lv = cls._block_generator_voltage(rated_power_mva)
            if (lv != expected_lv or vector_group != "YNd" or clock_number not in ((5, 11) if b_table10 else (11,))
                    or (seed != 42 and not b_table10_sampled) or nominal_frequency_hz not in (50., 60.)):
                raise RuntimeError(
                    "Block supports only FT-46 voltage pairs and additional Table 11 ratings in the same generator "
                    "voltage band, explicit HV 110/345, YNd11, 50/60 Hz and seed=42. YNd5 requires table10_midpoint "
                    "or table10_sampled, and other seeds require table10_sampled")
            if not (b_table12 or saturation_model == "unchanged") or (
                    zero_sequence_model != "unchanged" and not (b_block_zero or b_table10)):
                raise RuntimeError("Block requires unchanged saturation with unchanged or block_ynd11_equivalent "
                                   "zero sequence, or a Table 10 mode")
            block_selection = dict(generator_rated_power_mva=float(generator_rated_power_mva),
                high_voltage_kv=float(high_voltage_kv), low_voltage_kv=lv,
                basis="Generator MVA inclusive upper bounds 40/200/800/1200; explicit HV engineering choice, no project inference",
                sampling="Fixed Table 11 midpoint nameplate controls; not a full block sampler",
                validation="FT-46 copied type round trips; FT-47 sixteen complete creation offloads and final aggregate readbacks. Historical previews/individual envelopes and complete pre-creation baselines unavailable; no sizing or electrical response validation")
            if not b_legacy_block:
                block_selection["validation"] = "FT-64 readbacks and loaded load flows passed for this Block rating at both HV levels, 50 and 60 Hz. No sizing validation."
            if b_table10:
                block_selection["validation"] = (
                    "FT-65 readbacks, loaded load flows, voltage angles and faults passed for selected ratings of the "
                    "Table 10 Block modes. No sizing validation."
                )
            if b_table10_sampled:
                block_selection["sampling"] = "Seeded uniform draws from the Table 11 Block intervals"
        if not b_table12 and saturation_model not in ("unchanged", "native_polynomial"):
            raise RuntimeError(
                "saturation_model must be unchanged, native_polynomial, table12_polynomial or table12_author_table")
        b_saturation_corner = saturation_psi0_pu is not None or saturation_xmair_factor_of_uk is not None
        if b_saturation_corner and saturation_model == "unchanged":
            raise RuntimeError(
                "Saturation inputs require saturation_model=native_polynomial, table12_polynomial or "
                "table12_author_table")
        if saturation_model == "native_polynomial":
            if b_saturation_corner:
                if saturation_psi0_pu is None or saturation_xmair_factor_of_uk is None:
                    raise RuntimeError("Both saturation corner inputs are required")
                if (
                    isinstance(saturation_psi0_pu, bool)
                    or not isinstance(saturation_psi0_pu, (int, float))
                    or saturation_psi0_pu not in (1.20, 1.25)
                    or isinstance(saturation_xmair_factor_of_uk, bool)
                    or not isinstance(saturation_xmair_factor_of_uk, (int, float))
                    or saturation_xmair_factor_of_uk not in (1, 2)
                ):
                    raise RuntimeError("Saturation corners require explicit psi0 of 1.20 or 1.25 and xmair factor of 1 or 2")
            t_saturation_frequencies_hz = (50.0, 60.0) if b_saturation_corner else (60.0,)
            if (
                (voltage_class, rated_power_mva, vector_group, clock_number, seed) != ("110/20", 20.0, "YNd", 11, 42)
                or nominal_frequency_hz not in t_saturation_frequencies_hz
            ):
                if b_saturation_corner:
                    raise RuntimeError("Saturation corners require 20 MVA 110/20 kV 50/60 Hz YNd11 seed=42")
                raise RuntimeError("native_polynomial supports only the FT-41 point: 20 MVA 110/20 kV 60 Hz YNd11 seed=42")
            if zero_sequence_model != "unchanged":
                raise RuntimeError("native_polynomial cannot be combined with a separate zero_sequence_model")
        broader_zero = zero_sequence_model in ("dyn5_equivalent", "ynd11_25_equivalent")
        ynyn = zero_sequence_model == "ynyn_author_equivalent"
        physical_delta = zero_sequence_model == "ynyn_physical_delta_equivalent"
        physical_point = None
        if physical_delta:
            if ((voltage_class, rated_power_mva, vector_group, clock_number, seed) != ("380/110", 100., "YNyn", 0, 42)
                    or nominal_frequency_hz not in (50., 60.) or saturation_model != "unchanged"):
                raise RuntimeError("Physical delta requires 100 MVA 380/110 YNyn0, 50/60 Hz, seed=42 and unchanged saturation")
            points = {"C3D1": (3, 1.), "C3D4": (3, 4.), "C5D1": (5, 1.), "C5D4": (5, 4.)}
            if not isinstance(physical_delta_control, str) or physical_delta_control not in points:
                raise RuntimeError("physical_delta_control must be C3D1, C3D4, C5D1 or C5D4")
            if r0_r1_ratio is not None or x0_x1_ratio is not None:
                raise RuntimeError("Physical delta uses declared FT-53 branches, not author/Table 10 ratio inputs")
            physical_point = points[physical_delta_control]
        elif physical_delta_control is not None:
            raise RuntimeError("physical_delta_control requires ynyn_physical_delta_equivalent")
        ynyn_point = None
        if zero_sequence_model not in (
            "unchanged", "ynd11_equivalent", "dyn5_equivalent", "ynd11_25_equivalent",
            "ynyn_author_equivalent", "ynyn_physical_delta_equivalent", "yzn_ft60", "block_ynd11_equivalent",
            "table10_midpoint", "table10_sampled",
        ):
            raise RuntimeError("Unknown zero_sequence_model; see transformer discovery for restricted modes")
        if ynyn:
            if ((voltage_class, rated_power_mva, vector_group, clock_number, seed) != ("380/110", 100., "YNyn", 0, 42)
                    or nominal_frequency_hz not in (50., 60.)):
                raise RuntimeError("ynyn_author_equivalent requires 100 MVA 380/110 kV YNyn0, 50/60 Hz and seed=42")
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                   for v in (r0_r1_ratio, x0_x1_ratio)) or r0_r1_ratio != 1. or x0_x1_ratio not in (7.5, 2.4, 55., 3.5):
                raise RuntimeError("ynyn_author_equivalent requires explicit r0_r1_ratio=1 and x0_x1_ratio=7.5, 2.4, 55 or 3.5")
            ynyn_point = {7.5: (3, False, 6.5), 2.4: (3, True, 1.7), 55.: (5, False, 55.), 3.5: (5, True, 1.7)}[x0_x1_ratio]
        if zero_sequence_model == "unchanged" and (r0_r1_ratio is not None or x0_x1_ratio is not None):
            raise RuntimeError("Zero-sequence ratios require an explicit zero_sequence_model")
        if broader_zero:
            point = (("20/0.4", 0.4, "Dyn", 5, 1.5, 0.975) if zero_sequence_model == "dyn5_equivalent"
                     else ("110/20", 25.0, "YNd", 11, 2.15, 0.925))
            if ((voltage_class, rated_power_mva, vector_group, clock_number) != point[:4]
                    or nominal_frequency_hz not in (50.0, 60.0) or seed != 42):
                raise RuntimeError("New zero-sequence modes require the advertised FT-44 rating/vector/clock, 50/60 Hz and seed=42")
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                   for v in (r0_r1_ratio, x0_x1_ratio)) or (r0_r1_ratio, x0_x1_ratio) != point[4:]:
                raise RuntimeError("New zero-sequence modes require explicit FT-44 midpoint ratios; other ratios remain unsupported")
        if zero_sequence_model == "ynd11_equivalent":
            if ((voltage_class, rated_power_mva, vector_group, clock_number) != (
                    "110/20", 20.0, "YNd", 11)
                    or nominal_frequency_hz not in (50.0, 60.0)):
                raise RuntimeError("ynd11_equivalent supports only 20 MVA 110/20 kV 50 or 60 Hz YNd11")
        database = cls._load_evemtbench_database()
        if yzn:
            profiles = database["powerfactory"]["restricted_yzn_creation"]["profiles"]
            profile = profiles.get(yzn_profile) if isinstance(yzn_profile, str) else None
            if profile is None or (rated_power_mva, nominal_frequency_hz) != (profile["sn"], profile["frequency_hz"]):
                raise RuntimeError("yzn_profile must identify an exact FT-60 row matching rating and frequency")
        source = (dict(database["restricted_block_creation"], high_voltage_kv=float(high_voltage_kv),
                       low_voltage_kv=block_selection["low_voltage_kv"],
                       ratings=database["restricted_block_creation"][
                           "sampled_ratings" if b_table10_sampled else "ratings"])
                  if block_selection else database["classes"][voltage_class])
        if b_table10:
            if r0_r1_ratio is not None or x0_x1_ratio is not None:
                raise RuntimeError(f"{zero_sequence_model} resolves ratios from Table 10 and rejects manual ratios")
            if nominal_frequency_hz not in (50., 60.) or (seed != 42 and not b_table10_sampled):
                raise RuntimeError(f"{zero_sequence_model} requires 50/60 Hz"
                                   + ("" if b_table10_sampled else " and seed=42"))
            d_table10_rule = cls._table10_rule(
                source["zero_sequence_rules"], voltage_class, rated_power_mva, vector_group, clock_number,
                limb_count, delta_sampling_branch, high_voltage_kv,
                b_redirect=not (b_table10_sampled or b_table12),
            )
            i_table10_limbs = d_table10_rule["when"].get("limb_count", 3)
            # Only YNyn and Yzn have a published range for the magnetising ratio, in the author script.
            d_shunt = {"min": 100., "max": 100.}
            if vector_group in ("YNyn", "Yzn"):
                d_shunts = database["powerfactory"]["table10_table12_extension"]["zero_sequence_shunt_ratio"]
                d_shunt = d_shunts["internal_delta" if delta_sampling_branch else f"{i_table10_limbs}_limb"]
            # The Table 10 stream is separate, so the seeded nameplate draws below stay unchanged.
            o_table10_rng = random.Random(f"evemtbench-table10-{seed}")
            r0_r1_ratio, x0_x1_ratio, f_shunt_ratio = (
                round(o_table10_rng.uniform(d["min"], d["max"]), 6) if b_table10_sampled
                else round((d["min"] + d["max"]) / 2, 12)
                for d in (d_table10_rule["r0_r1_ratio"], d_table10_rule["x0_x1_ratio"], d_shunt)
            )
        rng = random.Random(seed)

        def sampled(value):
            if "value" in value:
                return float(value["value"])
            return round(rng.uniform(float(value["min"]), float(value["max"])), 6)

        rating = next(
            (
                item
                for item in source["ratings"]
                if math.isclose(
                    float(item["rated_power_mva"]),
                    rated_power_mva,
                )
            ),
            None,
        )
        if rating is None:
            available = ", ".join(
                str(item["rated_power_mva"])
                for item in source["ratings"]
            )
            raise RuntimeError(
                f"rated_power_mva must be one of: {available}"
            )
        if vector_group not in rating["vector_groups"]:
            raise RuntimeError(
                "vector_group must be one of: "
                + ", ".join(rating["vector_groups"])
            )
        vector = database["vector_groups"][vector_group]
        # A blank TypTr2 needs its technology and frequency before its
        # impedance fields become usable.
        attributes = {
            "nt2ph": 3,
            "frnom": nominal_frequency_hz,
            "itrmt": 0,
            "itrdr": 0.5,
            "itrdl": 0.5,
            "it0mt": 0,
            "tr2cn_h": vector["high_winding_connection"],
            "tr2cn_l": vector["low_winding_connection"],
            "nt2ag": clock_number,
            "strn": float(rating["rated_power_mva"]),
            "utrn_h": float(source["high_voltage_kv"]),
            "utrn_l": float(source["low_voltage_kv"]),
            "uktr": sampled(rating["short_circuit_voltage_pct"]),
            "pcutr": sampled(rating["winding_losses_kw"]),
            "pfe": sampled(rating["no_load_losses_kw"]),
            "curmg": sampled(rating["no_load_current_pct"]),
        }
        if yzn:
            attributes.update(uktr=profile["uk"], pcutr=profile["pcu"], pfe=profile["pfe"],
                              curmg=profile["curmg"], itrldf=0, iHyster=0, iIntDelta=0, iLimb=3, itapch=0)
        if ynyn or physical_delta:
            # FT-51 covers this diagnostic nameplate, not sampled no-load/loss data.
            attributes.update(uktr=15., pcutr=405., pfe=0., curmg=0.)
        item = {
            "name": type_name,
            "catalog_id": database["catalog_id"],
            "source_tables": database["source"]["tables"],
            "published_vector_groups": rating["vector_groups"],
            "selected_vector_group": vector_group,
            "clock_number": clock_number,
            "clock_numbers_referenced_in_text": vector[
                "clock_numbers_referenced_in_text"
            ],
            "parameters": {
                "rated_power_mva": attributes["strn"],
                "nominal_frequency_hz": attributes["frnom"],
                "high_voltage_kv": attributes["utrn_h"],
                "low_voltage_kv": attributes["utrn_l"],
                "short_circuit_voltage_pct": attributes["uktr"],
                "winding_losses_kw": attributes["pcutr"],
                "no_load_losses_kw": attributes["pfe"],
                "no_load_current_pct": attributes["curmg"],
            },
            "powerfactory_attributes": attributes,
            "unmapped_source_tables": database["powerfactory"][
                "unmapped_source_tables"
            ],
        }
        if block_selection:
            attributes.update(itrldf=0, iHyster=0, iIntDelta=0)
            item["block_voltage_selection"] = block_selection

        if yzn:
            r1 = profile["pcu"] / (1000 * rated_power_mva)
            x1 = math.sqrt((profile["uk"] / 100)**2 - r1**2)
            r0, x0 = r1 * profile["r0_r1"], x1 * profile["x0_x1"]
            derived = dict(ur0tr=100 * r0, uk0tr=100 * math.hypot(r0, x0))
            if profile["curmg"]:
                g = profile["pfe"] / (1000 * rated_power_mva)
                derived.update(gm1=g, xmlin=1 / math.sqrt((profile["curmg"] / 100)**2 - g**2))
            item["zero_sequence"] = dict(
                model=zero_sequence_model, yzn_profile=yzn_profile, validation="FT-60 native diagnostic row",
                required_native_defaults=dict(itrdr0=0.9, itrdl0=0.9),
                type_attributes=dict(r0pu=r0, x0pu=x0, zx0hl_n=profile["mag_ratio"], rtox0_n=0.),
                derived_type_attributes=derived,
                element_attributes=dict(neutConfig=0, cgnd_h=1, cgnd_l=0,
                                        re0tr_h=0., xe0tr_h=0., re0tr_l=0., xe0tr_l=0., nntap=0),
            )
        if zero_sequence_model != "unchanged" and not (physical_delta or yzn):
            if b_block_zero:
                rules = []
                for rule in source["zero_sequence_rules"]:
                    d_band = rule["when"]
                    d_rating = d_band["rated_power_mva"]
                    if (
                        d_band.get("high_voltage_kv", high_voltage_kv) == high_voltage_kv
                        and d_rating.get("min", 0) <= rated_power_mva <= d_rating.get("max", math.inf)
                        and d_rating.get("gt", 0) < rated_power_mva < d_rating.get("lt", math.inf)
                    ):
                        rules.append(rule)
            elif b_table10:
                rules = [d_table10_rule]
            else:
                rules = [rule for rule in source["zero_sequence_rules"]
                         if rule["when"] == (dict(limb_count=ynyn_point[0], internal_delta=ynyn_point[1]) if ynyn
                                             else {"vector_group": "Dyn"} if vector_group == "Dyn" else {"limb_count": 3})]
            if len(rules) != 1:
                raise RuntimeError("Expected one applicable Table 10 numerical-ratio rule")
            rule = rules[0]
            for label, value, spec in (
                ("r0_r1_ratio", r0_r1_ratio, rule["r0_r1_ratio"]),
                ("x0_x1_ratio", x0_x1_ratio, rule["x0_x1_ratio"]),
            ):
                lower, upper = spec["min"], spec["max"]
                if (isinstance(lower, bool) or isinstance(upper, bool)
                        or not math.isfinite(float(lower)) or not math.isfinite(float(upper))
                        or float(lower) > float(upper)):
                    raise RuntimeError("Invalid zero-sequence source interval")
                if b_block_zero:
                    f_midpoint = round((lower + upper) / 2, 12)
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != f_midpoint:
                        raise RuntimeError(f"block_ynd11_equivalent requires explicit midpoint {label}={f_midpoint:g}")
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or not math.isfinite(value) or not lower <= value <= upper):
                    raise RuntimeError(f"{label} must be a finite number in [{lower}, {upper}]")
            r1 = attributes["pcutr"] / (attributes["strn"] * 1000.0)
            z1 = attributes["uktr"] / 100.0
            if r1 > z1:
                raise RuntimeError("Transformer copper losses exceed short-circuit impedance")
            x1 = math.sqrt(max(0.0, z1 * z1 - r1 * r1))
            r0, x0 = r1 * float(r0_r1_ratio), x1 * float(x0_x1_ratio)
            item["zero_sequence"] = {
                "model": zero_sequence_model,
                "r0_r1_ratio": float(r0_r1_ratio),
                "x0_x1_ratio": float(x0_x1_ratio),
                "source_table": 10,
                "numeric_rule": rule,
                "type_attributes": {"r0pu": r0, "x0pu": x0},
                "derived_type_attributes": {"ur0tr": 100.0 * r0, "uk0tr": 100.0 * math.hypot(r0, x0)},
                "element_attributes": {"neutConfig": 0, "cgnd_h": 0, "re0tr_h": 0.0, "xe0tr_h": 0.0},
                "limitations": [
                    "Explicit impedance equivalent only; no physical limb/core model is configured.",
                    "Uses Table 10 three-limb numeric intervals without claiming limb/core validation.",
                    "HV star point is connected with zero neutral impedance; delta side has no star point.",
                    "Independent lossless reference only; original lossy-type absolute currents and RMS/EMT remain unvalidated.",
                    "Other ratings, frequencies, vector groups, internal-delta and magnetizing models are unsupported.",
                ],
            }
            if broader_zero or b_block_zero:
                i_limb_count = rule["when"]["limb_count"] if b_block_zero else 3
                suffix = "l" if vector_group == "Dyn" else "h"
                item["zero_sequence"]["type_attributes"].update(
                    itrmt=0, itrldf=0, iHyster=0, iIntDelta=0, iLimb=i_limb_count,
                    itrdr0=0.5, itrdl0=0.5, zx0hl_n=100.0, rtox0_n=0.0)
                item["zero_sequence"]["derived_type_attributes"].update(itrdr0_lv=0.5, itrdl0_lv=0.5)
                item["zero_sequence"]["element_attributes"] = {
                    "neutConfig": 0, "cgnd_" + suffix: 0, "re0tr_" + suffix: 0.0, "xe0tr_" + suffix: 0.0}
                item["zero_sequence"]["limitations"] = [
                    "Explicit impedance equivalent only; no physical limb/core response validation.",
                    "FT-43 type round trips; FT-44 lossless unloaded fault controls at midpoint nameplate/ratios, 50/60 Hz.",
                    "Seed=42 sampled Table 11 positive-sequence/loss parameters are retained, not replaced by diagnostic midpoints.",
                    "FT-45 compiled pasted evidence records four creator creations/readbacks; full creation responses and three independent type fields were not supplied. Original lossy-type absolute currents remain unvalidated.",
                    "Solid star grounding, out-of-service creation only; no saturation combination, other ratios/seeds/configurations, YNyn, Yzn or internal delta.",
                ]
            if b_table10:
                d_zero = item["zero_sequence"]
                b_ynyn = vector_group == "YNyn"
                b_yzn = vector_group == "Yzn"
                f_hv_share, f_lv_share = (0.9, 0.1) if b_ynyn or b_yzn else (0.5, 0.5)
                if b_ynyn:
                    d_zero.update(delta_sampling_branch=delta_sampling_branch, physical_internal_delta=False)
                    d_zero["element_attributes"].update(cgnd_l=0, re0tr_l=0., xe0tr_l=0.)
                elif vector_group == "Dyn":
                    d_zero["element_attributes"] = dict(neutConfig=0, cgnd_l=0, re0tr_l=0., xe0tr_l=0.)
                elif b_yzn:
                    # The FT-60 grounding is an isolated HV star point and a solidly grounded LV zigzag.
                    d_zero["element_attributes"] = dict(neutConfig=0, cgnd_h=1, cgnd_l=0, re0tr_h=0., xe0tr_h=0.,
                                                        re0tr_l=0., xe0tr_l=0., nntap=0)
                d_zero["type_attributes"] = dict(
                    itrmt=0, itrldf=0, iHyster=0, iIntDelta=0, iLimb=i_table10_limbs, r0pu=r0, x0pu=x0,
                    itrdr0=f_hv_share, itrdl0=f_hv_share, zx0hl_n=f_shunt_ratio, rtox0_n=0.,
                )
                if b_ynyn or b_yzn:
                    d_zero["type_attributes"]["itapch"] = 0
                d_zero["derived_type_attributes"].update(itrdr0_lv=f_lv_share, itrdl0_lv=f_lv_share)
                d_zero["limitations"] = [
                    "Table 10 midpoint impedance equivalent with sampled Table 11 nameplate and no-load losses.",
                    "Leakage and magnetising settings are engineering choices. Native internal delta is disabled.",
                    "Out-of-service creation only. FT-64 passed all 112 main-class readbacks and 224 loaded faults.",
                    "Current response supports the impedance equivalent. Physical core and limb response are outside scope.",
                ]
                if b_table10_sampled or b_table12 or b_yzn or clock_number == 5 and vector_group == "YNd":
                    # FT-64 covers the midpoint mode without saturation for Dyn5, YNd11 and YNyn0, FT-65 these additions.
                    d_zero["limitations"][0] = (
                        "Seeded Table 10 impedance equivalent with a sampled Table 11 nameplate."
                        if b_table10_sampled else "Table 10 midpoint impedance equivalent with a Table 11 nameplate."
                    )
                    d_zero["limitations"][2:] = [
                        "Out-of-service creation only. FT-65 passed 56 readbacks, load flows and voltage angles and 112 "
                        "loaded faults at selected ratings and seeds of the Table 10 modes, all without saturation.",
                        "Physical core and limb response are outside scope.",
                    ]
                if b_table10_sampled:
                    d_zero["sampling"] = "Seeded uniform draws from a separate Table 10 stream"
                if star_point_resistance_ohm is not None:
                    d_star = cls._table16_star_point(
                        vector, attributes["utrn_h"], attributes["utrn_l"], star_point_resistance_ohm)
                    d_zero["star_point_resistance"] = d_star
                    d_zero["element_attributes"][d_star["powerfactory_attribute"]] = d_star["resistance_ohm"]
                    d_zero["limitations"].append(
                        "FT-66 passed 16 readbacks, load flows and earth faults of the star point resistance from "
                        "Table 16. EMT with this option is outside scope."
                    )
            if b_block_zero:
                item["zero_sequence"]["limitations"] = [
                    "Table 10 midpoint impedance equivalent with fixed Table 11 nameplates.",
                    "Solid HV star grounding, equal leakage split and zero-sequence magnetising settings "
                    "are engineering choices. The limb selector does not establish physical core response.",
                    "Out-of-service creation only. FT-62 passed all 16 readbacks and 32 loaded HV faults.",
                    "Current response supports the terminal impedance equivalent. Readback confirms the leakage split.",
                ]
                if not b_legacy_block:
                    item["zero_sequence"]["limitations"][-2:] = [
                        "Out-of-service creation only. FT-64 passed 56 readbacks and 112 loaded HV faults for the 14 additional ratings.",
                        "Current response supports the terminal impedance equivalent. Readback confirms the leakage split.",
                    ]
            if ynyn:
                zero = item["zero_sequence"]
                zero.update(limb_selector=ynyn_point[0], source_delta_sampling_branch=ynyn_point[1],
                    physical_internal_delta=False, zx0hl_n=ynyn_point[2],
                    positive_nameplate="Fixed FT-51 diagnostic midpoint; pfe=curmg=0, winding resistance retained; not sampled Table 11 losses",
                    required_native_defaults=dict(iIntDelta=0, itrdr0=.9, itrdl0=.9),
                    validation="FT-50 native assignments and FT-51 isolated fault controls passed; FT-52 eight integrated out-of-service creations/readbacks passed; no integrated response validation")
                zero["type_attributes"] = dict(itrmt=0, itrldf=0, iHyster=0, iIntDelta=0,
                    iLimb=ynyn_point[0], itapch=0, r0pu=r0, x0pu=x0, zx0hl_n=ynyn_point[2], rtox0_n=0.)
                zero["derived_type_attributes"].update(itrdr0=.9, itrdl0=.9, itrdr0_lv=.1, itrdl0_lv=.1)
                zero["element_attributes"] = dict(neutConfig=0, cgnd_h=0, cgnd_l=0,
                    re0tr_h=0., xe0tr_h=0., re0tr_l=0., xe0tr_l=0.)
                zero["limitations"] = [
                    "Only four explicit FT-51 midpoint zero-sequence rows, 100 MVA 380/110 kV YNyn0, 50/60 Hz, seed=42, out-of-service creation.",
                    "Author delta_sampling_branch selects numeric ranges only; native iIntDelta remains zero. No physical internal-delta support.",
                    "Fresh 0.9 distribution defaults are verified, not overridden or fitted. Table 10 ratios set r0pu/x0pu; magnetizing ratio is separate.",
                    "No-load branch is disabled (pfe=curmg=0), winding resistance retained; not the source generator or a full Table 11 sampler.",
                    "FT-52 eight integrated out-of-service creations/readbacks passed; recorded-field preservation only, no integrated response validation. FT-51 console retained 25 scenario warnings in a combined log; not warning-free.",
                    "Other ratios/seeds/ratings, lossy no-load response, physical core/limb, Yzn, saturation combinations and RMS/EMT remain unsupported.",
                ]
        if physical_delta:
            limb, scale = physical_point
            x1 = math.sqrt(.15**2-.00405**2)
            h, l, t = complex(.0015, .35*x1), complex(.00255, .65*x1), scale*complex(.0009, .18)
            measured = dict(hls=h+l-l*l/(l+t), hlo=h+t, lho=l+t)
            measurement_attributes = {field:value for suffix,z in measured.items()
                for field,value in (("r0pu_"+suffix,z.real),("x0pu_"+suffix,z.imag))}
            initial = dict(nt2ph=3, frnom=nominal_frequency_hz, strn=100., utrn_h=380., utrn_l=110.,
                tr2cn_h="YN", tr2cn_l="YN", nt2ag=0, it0mt=0, itrmt=0, itrldf=0, iHyster=0,
                iIntDelta=0, iLimb=limb, itapch=0, r1pu=.00405, x1pu=x1, pfe=0., curmg=0.,
                itrdr=.5, itrdl=.5, r0pu=(h+l).real, x0pu=(h+l).imag,
                itrdr0=.0015/.00405, itrdl0=.35, zx0hl_n=abs(t)/abs(h+l), rtox0_n=t.real/t.imag)
            item["zero_sequence"] = dict(model=zero_sequence_model, physical_delta_control=physical_delta_control,
                physical_internal_delta=True, limb_selector=limb, delta_impedance_scale=scale,
                source_table=None, basis="FT-53 declared passive-T native controls, NOT author Table 10 assignments",
                branches_pu={k:dict(real=z.real,imag=z.imag) for k,z in (("hv",h),("lv",l),("tertiary",t))},
                required_native_defaults=dict(iIntDelta=0),
                required_units={k:"p.u." for k in measurement_attributes},
                # Preserve the Lab per-field commit order, including enabling delta before measurements.
                type_attribute_stages=[{k:v} for k,v in initial.items()]+[dict(iIntDelta=1)]+[{k:v} for k,v in measurement_attributes.items()],
                type_attributes=dict({k:v for k,v in initial.items() if k not in ("itrdr0", "itrdl0")}, iIntDelta=1, **measurement_attributes),
                derived_type_attributes=dict(ur0tr=100*(h+l).real,uk0tr=100*abs(h+l)),
                element_attributes=dict(neutConfig=0,cgnd_h=0,cgnd_l=0,re0tr_h=0.,xe0tr_h=0.,re0tr_l=0.,xe0tr_l=0.),
                validation="FT-53 copied-type mapping and isolated faults passed with warnings; FT-54 eight fresh out-of-service creations/readbacks passed; no integrated response validation",
                limitations=["Four FT-53 controls only, 100 MVA 380/110 YNyn0, 50/60 Hz, seed=42, out-of-service creation.",
                    "Native iIntDelta=1 equivalent, not author delta-sampling label, general Table 10 or physical core/limb validation.",
                    "Fixed diagnostic nameplate uk=15%, Pcu=405 kW, pfe=curmg=0; winding resistance retained; not full sampled losses.",
                    "FT-54 fresh-type creation/readback passed for eight out-of-service objects; no integrated calculation certification.",
                    "FT-53 combined console retains nine scenario warnings and earlier launcher failure; exact configured scripts not supplied, launcher hash unreconciled.",
                    "No other branches/ratings/seeds, tertiary thermal/current rating, Yzn, saturation combinations or RMS/EMT response."])
        if saturation_model != "unchanged":
            g = attributes["pfe"] / (1000 * attributes["strn"])
            y = attributes["curmg"] / 100
            if not (0 < g < y):
                raise RuntimeError("Sampled no-load data cannot define a positive lossy magnetizing branch")
        if b_table12:
            f_psi0_pu, f_xmair_factor, b_drawn = cls._table12_point(
                database["saturation"], seed, saturation_psi0_pu, saturation_xmair_factor_of_uk)
            # Limb, zero-sequence and grounding data stay in the Table 10 item. Only itrmt is replaced here.
            item["saturation"] = {
                "model": saturation_model, "source_table": 12,
                "sampling": ("Seeded uniform draws from a separate Table 12 stream" if b_drawn
                             else "Explicit values inside the Table 12 intervals"),
                "xmair_factor_of_uk": f_xmair_factor,
                "type_attributes": {
                    "itrmt": 2, "itrldf": 0, "iHyster": 0, "iIntDelta": 0, "psi0": f_psi0_pu,
                    "ksat": int(database["saturation"]["saturation_sharpness"]["value"]),
                    "xmair": f_xmair_factor * attributes["uktr"] / 100.0,
                },
                "derived_type_attributes": {"xmlin": 1 / math.sqrt(y*y - g*g), "gm1": g},
                "element_attributes": {},
                "limitations": [
                    "Native PowerFactory polynomial for EMT. RMS saturation stays disabled.",
                    "Out-of-service creation only. FT-65 passed eight saturation readbacks and 24 no-load EMT runs of "
                    "eight types with the creator's field values.",
                    "FT-68 passed EMT runs of four of these types under load and during one cleared earth fault. "
                    "Other faults have not been tested.",
                    "Sampled iron losses and no-load current are retained as type data.",
                    "The native curve already bends below 1.11 pu flux, where Equation 4 of the paper is linear. The "
                    "EMT no-load current at rated voltage is therefore higher than the Table 11 value.",
                    "Remanence and hysteresis are outside scope.",
                ],
            }
        if b_author_table:
            d_saturation, d_recipe = item["saturation"], database["saturation"]["author_table"]
            d_polynomial, f_xmlin_pu = d_saturation["type_attributes"], d_saturation["derived_type_attributes"]["xmlin"]
            l_current_pu, l_flux_pu = cls._author_saturation_table(
                d_recipe, f_xmlin_pu, d_polynomial["xmair"], d_polynomial["psi0"], d_polynomial["ksat"])
            d_saturation["curve_parameters"] = {s_name: d_polynomial[s_name] for s_name in ("psi0", "ksat", "xmair")}
            d_saturation["type_attributes"] = {
                "itrmt": 3, "itrldf": 0, "iHyster": 0, "iIntDelta": 0,
                "satcur": l_current_pu, "satflux": l_flux_pu,
                "iInterPol": d_recipe["interpolation_code"], "smoothfac": d_recipe["smoothing_factor_pct"],
            }
            d_saturation["limitations"] = [
                "Table of peak current and peak flux from the author script for EMT. RMS saturation stays disabled.",
                "Out-of-service creation only. FT-67 passed readback and EMT runs without load for eight sampled "
                "types. FT-68 passed EMT runs of four of them under load and during one cleared earth fault. Other "
                "faults have not been tested.",
                "The table is linear up to 1.11 pu flux, as in Equation 4 of the paper. A straight line connects "
                "1.11 and 1.2 pu, where Equation 4 uses the polynomial.",
                "The smoothing factor rounds the corners of the table slightly. FT-67 measured the effect, which the "
                "PowerFactory technical reference does not describe for this table.",
                "Sampled iron losses and no-load current are retained as type data.",
                "Remanence and hysteresis are outside scope.",
            ]
        if saturation_model == "native_polynomial":
            item["saturation"] = {
                "model": saturation_model, "source_table": 12,
                "sampling": "Fixed FT-41 diagnostic point; no new random draws or full Table 12 sampler",
                "type_attributes": {"itrmt": 2, "itrldf": 0, "iLimb": 3, "iIntDelta": 0,
                    "iHyster": 0, "psi0": 1.225, "ksat": 15, "xmair": 0.15,
                    "r0pu": 0.0, "x0pu": 0.03, "itrdl0": 0.9, "itrdr0": 0.9},
                "derived_type_attributes": {"xmlin": 1 / math.sqrt(y*y - g*g), "gm1": g,
                    "itrdl0_lv": 0.1, "itrdr0_lv": 0.1},
                "element_attributes": {"neutConfig": 0, "cgnd_h": 0, "re0tr_h": 0.0, "xe0tr_h": 0.0},
                "limitations": [
                    "Native polynomial equivalent only; not the paper's complete piecewise characteristic.",
                    "FT-41 covers one lossy no-load parameter point at 60 Hz; FT-42 adds creator creation/readback only, without simulation.",
                    "Fixed R0/X0, leakage split and solid HV grounding reproduce the diagnostic; not Table 10 samples.",
                    "Sampled iron losses and no-load current are retained; RMS saturation stays disabled.",
                    "Other seeds, frequencies, ratings, vector groups, core models, mode combinations and inrush/hysteresis are unsupported.",
                ],
            }
            if b_saturation_corner:
                d_saturation = item["saturation"]
                d_saturation["sampling"] = "Explicit FT-61 lossy Table 12 corner; no additional random draws"
                d_saturation["type_attributes"].update(
                    psi0=float(saturation_psi0_pu),
                    xmair=saturation_xmair_factor_of_uk * attributes["uktr"] / 100.0,
                )
                d_saturation["limitations"] = [
                    "Native polynomial equivalent for the eight lossy FT-61 corners.",
                    "FT-63 passed all eight out-of-service creator readbacks with zero calculations.",
                    "A later lab readback matched the FT-61 source type, including its zero-sequence split, so the lossy FT-61 EMT results apply to the creator's type data at these eight corners. The creator's own types have not been run in EMT.",
                    "Sampled iron losses and no-load current are retained. RMS saturation stays disabled.",
                    "Out-of-service creation only. Lossless corners, mode combinations, loaded operation, "
                    "inrush, remanence, hysteresis and full Table 12 sampling are outside this scope.",
                ]
        return item

    @classmethod
    def create_evemtbench_component(
        cls,
        component_type: str,
        parameters: dict[str, Any],
    ) -> dict[str, Any]:
        """Route one component request to its validated EvEMTBench creator."""
        creators = cls._evemtbench_creators
        kind = str(component_type or "").strip().lower().replace("-", "_")
        method_name = creators.get(kind)
        supported = ", ".join(creators)
        if method_name is None:
            return {
                "success": False,
                "applied": False,
                "component_type": kind,
                "message": f"component_type must be one of: {supported}",
            }
        if not isinstance(parameters, dict):
            return {
                "success": False,
                "applied": False,
                "component_type": kind,
                "message": "parameters must be an object",
            }

        options = dict(parameters)
        private = sorted(
            str(name) for name in options if str(name).startswith("_")
        )
        if private:
            return {
                "success": False,
                "applied": False,
                "component_type": kind,
                "message": (
                    "parameters must not contain private options: "
                    + ", ".join(private)
                ),
            }

        creator = getattr(cls, method_name)
        try:
            inspect.signature(creator).bind(**options)
        except TypeError as exc:
            return {
                "success": False,
                "applied": False,
                "component_type": kind,
                "message": f"Invalid {kind} parameters: {exc}",
            }

        result = dict(creator(**options))
        result["component_type"] = kind
        return result

    @classmethod
    def create_evemtbench_transformer(
        cls,
        voltage_class: str,
        rated_power_mva: float,
        nominal_frequency_hz: float,
        vector_group: str,
        clock_number: int,
        transformer_name: str,
        type_name: str,
        high_voltage_bus_name: str,
        low_voltage_bus_name: str,
        grid_name: str = "",
        seed: int = 0,
        out_of_service: bool = False,
        confirmation: str = "",
        open_digsilent: bool = True,
        zero_sequence_model: str = "unchanged",
        r0_r1_ratio: Optional[float] = None,
        x0_x1_ratio: Optional[float] = None,
        saturation_model: str = "unchanged",
        generator_rated_power_mva: Optional[float] = None,
        high_voltage_kv: Optional[float] = None,
        physical_delta_control: Optional[str] = None,
        yzn_profile: Optional[str] = None,
        saturation_psi0_pu: Optional[float] = None,
        saturation_xmair_factor_of_uk: Optional[float] = None,
        limb_count: Optional[int] = None,
        delta_sampling_branch: Optional[bool] = None,
        star_point_resistance_ohm: Optional[float] = None,
    ) -> dict[str, Any]:
        """Preview or create a new database-backed TypTr2 and ElmTr2."""
        voltage_class = str(voltage_class or "").strip()
        vector_group = str(vector_group or "").strip()
        transformer_name = str(transformer_name or "").strip()
        type_name = str(type_name or "").strip()
        high_bus_name = str(high_voltage_bus_name or "").strip()
        low_bus_name = str(low_voltage_bus_name or "").strip()
        created_type = None
        created_type_folder = None
        equipment_folder = None
        type_folder = None
        grid = None

        def failure(message, **extra):
            result = {
                "success": False,
                "applied": False,
                "type_created": False,
                "transformer_created": False,
                "message": message,
            }
            result.update(extra)
            return result

        for field_name, value in (
            ("out_of_service", out_of_service),
            ("open_digsilent", open_digsilent),
        ):
            if not isinstance(value, bool):
                return failure(f"{field_name} must be a boolean")

        try:
            database = cls._load_evemtbench_database()
        except Exception as exc:
            return failure(str(exc))
        if voltage_class not in database["classes"] and voltage_class != "Block":
            return failure(
                "voltage_class must be one of: "
                + ", ".join(list(database["classes"]) + ["Block"])
            )
        for field_name, value in (
            ("transformer_name", transformer_name),
            ("type_name", type_name),
            ("high_voltage_bus_name", high_bus_name),
            ("low_voltage_bus_name", low_bus_name),
        ):
            if not value:
                return failure(f"{field_name} must not be empty")
        for field_name, value in (
            ("transformer_name", transformer_name),
            ("type_name", type_name),
        ):
            if len(value) > cls._max_loc_name_length:
                return failure(
                    f"{field_name} must be at most "
                    f"{cls._max_loc_name_length} characters"
                )
        if high_bus_name.casefold() == low_bus_name.casefold():
            return failure("Transformer buses must be different")
        if isinstance(rated_power_mva, bool):
            return failure("rated_power_mva must be a number")
        try:
            rated_power = float(rated_power_mva)
        except (TypeError, ValueError):
            return failure("rated_power_mva must be a number")
        if not math.isfinite(rated_power) or rated_power <= 0:
            return failure("rated_power_mva must be a finite positive number")
        if isinstance(nominal_frequency_hz, bool):
            return failure("nominal_frequency_hz must be 50 or 60")
        try:
            nominal_frequency = float(nominal_frequency_hz)
        except (TypeError, ValueError):
            return failure("nominal_frequency_hz must be 50 or 60")
        available_frequencies = database["sampling"][
            "nominal_frequencies_hz"
        ]
        if nominal_frequency not in available_frequencies:
            return failure("nominal_frequency_hz must be 50 or 60")
        if (
            isinstance(clock_number, bool)
            or not isinstance(clock_number, int)
            or not 0 <= clock_number <= 11
        ):
            return failure("clock_number must be an integer from 0 to 11")
        if isinstance(seed, bool) or not isinstance(seed, int):
            return failure("seed must be an integer")

        try:
            item = cls._evemtbench_transformer_plan(
                voltage_class,
                rated_power,
                nominal_frequency,
                vector_group,
                clock_number,
                type_name,
                seed,
                zero_sequence_model,
                r0_r1_ratio,
                x0_x1_ratio,
                saturation_model,
                generator_rated_power_mva,
                high_voltage_kv,
                physical_delta_control,
                yzn_profile,
                saturation_psi0_pu=saturation_psi0_pu,
                saturation_xmair_factor_of_uk=saturation_xmair_factor_of_uk,
                limb_count=limb_count,
                delta_sampling_branch=delta_sampling_branch,
                star_point_resistance_ohm=star_point_resistance_ohm,
            )
        except Exception as exc:
            return failure(str(exc))

        # The Table 10 modes, also with Table 12 saturation or for Block, may be created in service.
        b_switch_on = zero_sequence_model in ("table10_midpoint", "table10_sampled") and not out_of_service
        if not b_switch_on and not out_of_service:
            if saturation_model != "unchanged":
                return failure(f"{saturation_model} integrated testing requires out_of_service=True")
            if voltage_class == "Block":
                return failure("Block integrated testing requires out_of_service=True")
            if zero_sequence_model in ("dyn5_equivalent", "ynd11_25_equivalent", "ynyn_author_equivalent",
                                       "ynyn_physical_delta_equivalent", "yzn_ft60"):
                return failure("New zero-sequence integrated testing requires out_of_service=True")
        if b_switch_on:
            for s_part in ("zero_sequence", "saturation"):
                if s_part in item:
                    item[s_part]["limitations"] = [
                        s.removeprefix("Out-of-service creation only. ") for s in item[s_part]["limitations"]]

        yzn = zero_sequence_model == "yzn_ft60"
        # Opt-in restricted modes are built out of service in a grid at the planned frequency.
        restricted_opt_in = (
            saturation_model != "unchanged"
            or voltage_class == "Block"
            or zero_sequence_model in ("dyn5_equivalent", "ynd11_25_equivalent", "ynyn_author_equivalent",
                                       "ynyn_physical_delta_equivalent", "yzn_ft60", "table10_midpoint", "table10_sampled")
        )
        confirmation_prefix = (
            f"CREATE {transformer_name} WITH {type_name} {voltage_class} "
            f"{rated_power:g}MVA {vector_group}{clock_number} "
            f"{nominal_frequency:g}Hz seed={seed} "
            f"grid={grid_name or '<active>'} "
            f"buses={high_voltage_bus_name}->{low_voltage_bus_name} "
            f"out_of_service={int(bool(out_of_service))}"
        )

        try:
            app = cls._get_application(open_digsilent)
            if app.GetActiveProject() is None:
                raise RuntimeError("No PowerFactory project is active")

            equipment_folder = app.GetProjectFolder("equip")
            if equipment_folder is None:
                raise RuntimeError(
                    "Equipment Type Library is unavailable: "
                    "GetProjectFolder('equip') returned None"
                )

            type_folders = cls._find_named_contents(
                equipment_folder,
                "Transformer Types",
                "IntPrjfolder",
            )
            if len(type_folders) > 1:
                raise RuntimeError(
                    "Multiple Transformer Types folders were found"
                )
            type_folder = type_folders[0] if type_folders else None

            if cls._find_named_contents(
                equipment_folder,
                type_name,
                "TypTr2",
            ):
                raise RuntimeError(
                    f"Transformer type already exists: {type_name}"
                )

            grid = cls._select_grid(app, grid_name)
            if restricted_opt_in:
                grid_frequency = float(grid.GetAttribute("frnom"))
                if grid_frequency != nominal_frequency:
                    if yzn:
                        raise RuntimeError("FT-60 Yzn requires the selected grid frequency to match the profile")
                    raise RuntimeError(
                        f"Restricted creation requires the selected grid frequency ({grid_frequency:g} Hz) "
                        f"to match the planned {nominal_frequency:g} Hz"
                    )
            if cls._find_named_contents(
                grid,
                transformer_name,
                "ElmTr2",
            ):
                raise RuntimeError(
                    f"Transformer already exists in the selected grid: "
                    f"{transformer_name}"
                )
            high_bus = cls._select_bus(grid, high_bus_name)
            low_bus = cls._select_bus(grid, low_bus_name)
            transformer_class = (item["parameters"] if voltage_class == "Block"
                                 else database["classes"][voltage_class])
            for label, bus, expected in (
                (
                    "high-voltage",
                    high_bus,
                    float(transformer_class["high_voltage_kv"]),
                ),
                (
                    "low-voltage",
                    low_bus,
                    float(transformer_class["low_voltage_kv"]),
                ),
            ):
                actual = float(bus.GetAttribute("uknom"))
                if not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-6):
                    raise RuntimeError(
                        f"{label} bus nominal voltage is {actual:g} kV; "
                        f"expected {expected:g} kV for {voltage_class}"
                    )

            type_destination = {
                "equipment_folder": equipment_folder.GetFullName(),
                "type_folder": type_folder.GetFullName() if type_folder is not None else None,
                "create_folder": type_folder is None,
            }
            # Zero-sequence modes already bind the destination inside the item; keep their tokens unchanged.
            separate_destination = {}
            if "zero_sequence" in item:
                item["zero_sequence"]["type_destination"] = type_destination
            else:
                separate_destination = {"type_destination": type_destination}
            required_confirmation = cls._creation_confirmation_token(
                confirmation_prefix,
                {
                    **separate_destination,
                    "component": "transformer",
                    "catalog_id": database["catalog_id"],
                    "resolved_item": item,
                    "voltage_class": voltage_class,
                    "rated_power_mva": rated_power,
                    "nominal_frequency_hz": nominal_frequency,
                    "vector_group": vector_group,
                    "clock_number": clock_number,
                    "transformer_name": transformer_name,
                    "type_name": type_name,
                    "high_voltage_bus_name": high_bus_name,
                    "low_voltage_bus_name": low_bus_name,
                    "requested_grid_name": str(grid_name or "").strip(),
                    "resolved_grid": grid.GetFullName(),
                    "resolved_high_voltage_bus": high_bus.GetFullName(),
                    "resolved_low_voltage_bus": low_bus.GetFullName(),
                    "seed": seed,
                    "out_of_service": bool(out_of_service),
                },
            )

            result = {
                "success": True,
                "applied": False,
                "type_created": False,
                "transformer_created": False,
                "voltage_class": voltage_class,
                "zero_sequence_model": zero_sequence_model,
                "seed": seed,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "target": {
                    "grid": grid.GetFullName(),
                    "transformer_name": transformer_name,
                    "type_name": type_name,
                    "high_voltage_bus": high_bus.GetFullName(),
                    "low_voltage_bus": low_bus.GetFullName(),
                    "out_of_service": bool(out_of_service),
                },
                "equipment_folder": (
                    type_folder or equipment_folder
                ).GetFullName(),
                "item": item,
                "confirmation_required": required_confirmation,
                "message": (
                    "Preview only; no transformer type, grid element, cubicle, "
                    "or switch was created. "
                    + ("Saturation settings remain unchanged. " if "saturation" not in item
                       else "Saturation table of the author script selected; RMS saturation remains disabled. "
                       if saturation_model == "table12_author_table"
                       else "Restricted native polynomial equivalent selected; RMS saturation remains disabled. ")
                    + "Complete paper saturation and full Table 10 core/limb mapping remain unsupported."
                ),
            }
            if b_switch_on:
                result["warnings"] = [
                    "The transformer is switched into service after its readback. This changes the load flow and the "
                    "fault currents of the network.",
                    "The creator does not check the phase shift, the loading or the star point earthing against the "
                    "existing network.",
                    "Creation in service has not been validated in PowerFactory yet.",
                ]
            if not confirmation:
                return result
            if confirmation != required_confirmation:
                return failure(
                    f"confirmation must exactly match: {required_confirmation}",
                    item=item,
                )

            if type_folder is None:
                type_folder = equipment_folder.CreateObject(
                    "IntPrjfolder",
                    "Transformer Types",
                )
                if type_folder is None:
                    raise RuntimeError(
                        "Could not create Transformer Types folder"
                    )
                created_type_folder = type_folder

            created_type = type_folder.CreateObject("TypTr2", type_name)
            if created_type is None:
                raise RuntimeError(
                    f"Could not create transformer type: {type_name}"
                )
            if created_type.GetClassName() != "TypTr2":
                raise RuntimeError("PowerFactory created an unexpected type class")
            attributes = item["powerfactory_attributes"]
            structural_names = {
                "nt2ph",
                "frnom",
                "itrmt",
                "itrdr",
                "itrdl",
                "it0mt",
                "tr2cn_h",
                "tr2cn_l",
                "nt2ag",
            }
            if voltage_class == "Block" or yzn:
                structural_names.update(("itrldf", "iHyster", "iIntDelta"))
            if yzn:
                structural_names.update(("iLimb", "itapch"))
            structural = {
                name: value
                for name, value in attributes.items()
                if name in structural_names
            }
            electrical = {
                name: value
                for name, value in attributes.items()
                if name not in structural_names
            }
            nameplate = {
                name: electrical.pop(name)
                for name in ("strn", "utrn_h", "utrn_l")
            }
            resistance_pu = electrical["pcutr"] / (
                nameplate["strn"] * 1000.0
            )
            impedance_pu = electrical["uktr"] / 100.0
            if resistance_pu > impedance_pu:
                raise RuntimeError(
                    "Transformer copper losses exceed the sampled "
                    "short-circuit impedance"
                )
            performance = {
                "r1pu": resistance_pu,
                "x1pu": math.sqrt(
                    max(0.0, impedance_pu**2 - resistance_pu**2)
                ),
                "pfe": electrical["pfe"],
                "curmg": electrical["curmg"],
            }

            def commit_type_attributes(values, stage, direct=False):
                if direct:
                    for name, value in values.items():
                        setattr(created_type, name, value)
                        cls._verify_attributes(
                            created_type,
                            {name: value},
                            "Transformer type",
                            "immediately after direct assignment",
                        )
                else:
                    cls._set_and_verify_attributes(
                        created_type,
                        values,
                        "Transformer type",
                    )
                code = created_type.WriteChangesToDb()
                if code not in (0, None):
                    if yzn:
                        raise RuntimeError(f"Transformer type commit failed at {stage}: {code}")
                    if stage == "physical delta ordered input":
                        raise RuntimeError(f"Physical-delta type commit failed: {code}")
                cls._verify_attributes(
                    created_type,
                    values,
                    "Transformer type",
                    f"after committing {stage} attributes",
                )

            commit_type_attributes(structural, "structural")
            commit_type_attributes(nameplate, "nameplate")
            if yzn:
                # The FT-60 mapping writes excitation with iron loss zero, then restores iron loss.
                commit_type_attributes(dict(performance, pfe=0.), "linear performance", direct=True)
                commit_type_attributes({"pfe": performance["pfe"]}, "iron loss", direct=True)
            else:
                commit_type_attributes(performance, "performance", direct=True)
            cls._verify_attributes(
                created_type,
                {
                    name: electrical[name]
                    for name in ("pcutr", "uktr", "pfe", "curmg")
                },
                "Transformer type",
                "after deriving source performance values",
            )
            cls._verify_attributes(
                created_type,
                attributes,
                "Transformer type",
                "after completing transformer type initialization",
            )
            retained_zero_sequence = retained_zero_derived = None
            if "zero_sequence" in item:
                zero = item["zero_sequence"]
                if "required_native_defaults" in zero:
                    cls._verify_attributes(created_type, zero["required_native_defaults"],
                                           "Transformer native defaults", "before zero-sequence assignment; do not override")
                for field, unit in zero.get("required_units", {}).items():
                    if str(created_type.GetAttributeUnit(field)).strip() != unit:
                        raise RuntimeError(f"Unverified physical-delta measurement unit: {field}")
                if "type_attribute_stages" in zero:
                    for stage in zero["type_attribute_stages"]:
                        commit_type_attributes(stage, "physical delta ordered input", direct=True)
                else:
                    commit_type_attributes(zero["type_attributes"], "zero sequence", direct=True)
                retained_zero_sequence = cls._verify_attributes(
                    created_type, zero["type_attributes"], "Transformer zero sequence")
                retained_zero_derived = cls._verify_attributes(
                    created_type, zero["derived_type_attributes"], "Transformer zero sequence",
                    "after deriving uk0 and ur0")
                cls._verify_attributes(created_type, attributes, "Transformer type",
                                       "after zero-sequence assignment")
            retained_saturation = retained_saturation_derived = None
            if "saturation" in item:
                saturation = item["saturation"]
                if "satcur" in saturation["type_attributes"]:
                    # FT-58 got conversion errors when the mode came first. The complete table is therefore
                    # committed while the type is still linear, and only then is the mode changed.
                    d_table = {s_name: value for s_name, value in saturation["type_attributes"].items()
                               if s_name != "itrmt"}
                    cls._verify_attributes(created_type, {"itrmt": 0}, "Transformer type", "before the saturation table")
                    for s_name, value in d_table.items():
                        created_type.SetAttribute(s_name, value)
                    i_code = created_type.WriteChangesToDb()
                    if i_code not in (0, None):
                        raise RuntimeError(f"Saturation table commit failed: {i_code}")
                    cls._verify_attributes(created_type, dict(d_table, itrmt=0), "Transformer saturation",
                                           "after committing the saturation table")
                    commit_type_attributes({"itrmt": saturation["type_attributes"]["itrmt"]}, "saturation mode",
                                           direct=True)
                else:
                    commit_type_attributes(saturation["type_attributes"], "native saturation", direct=True)
                retained_saturation = cls._verify_attributes(created_type, saturation["type_attributes"], "Transformer saturation")
                retained_saturation_derived = cls._verify_attributes(created_type, saturation["derived_type_attributes"], "Transformer saturation derived")
                cls._verify_attributes(created_type, {n: v for n, v in attributes.items() if n != "itrmt"},
                                       "Transformer type", "after saturation assignment; sampled losses retained")
                if "zero_sequence" in item:
                    # Saturation replaces itrmt, so the reported Table 10 data are read again without it.
                    retained_zero_sequence = cls._verify_attributes(
                        created_type, {n: v for n, v in zero["type_attributes"].items() if n != "itrmt"},
                        "Transformer zero sequence", "after saturation assignment")
                    retained_zero_derived = cls._verify_attributes(
                        created_type, zero["derived_type_attributes"], "Transformer zero sequence",
                        "after saturation assignment")
            if str(created_type.GetAttribute("loc_name")) != type_name:
                raise RuntimeError(
                    f"PowerFactory did not retain type name: {type_name}"
                )
            item["full_name"] = created_type.GetFullName()

            element_attributes = {
                "typ_id": created_type,
                "outserv": int(out_of_service or b_switch_on),
            }
            if "zero_sequence" in item:
                element_attributes.update(item["zero_sequence"]["element_attributes"])
            if "saturation" in item:
                element_attributes.update(item["saturation"]["element_attributes"])
            _, _, created_transformer, retained_element = cls._create_connected_element(
                app,
                "ElmTr2",
                "Transformer",
                transformer_name,
                (high_bus_name, low_bus_name),
                grid_name,
                attributes=element_attributes,
                connection_attributes=("bushv", "buslv"),
                start_out_of_service=restricted_opt_in,
                switch_on=b_switch_on,
            )

            result.update({
                "applied": True,
                "type_created": True,
                "transformer_created": True,
                "created_type": created_type.GetFullName(),
                "created_transformer": created_transformer.GetFullName(),
                "message": (
                    f"Created TypTr2 '{type_name}' and connected ElmTr2 "
                    f"'{transformer_name}'"
                ),
            })
            if "zero_sequence" in item or "saturation" in item:
                retained_element["typ_id"] = created_type.GetFullName()
                result.update(retained_zero_sequence_attributes=retained_zero_sequence,
                              retained_zero_sequence_derived_attributes=retained_zero_derived,
                              retained_element_attributes=retained_element)
            if "saturation" in item:
                result.update(retained_saturation_attributes=retained_saturation,
                              retained_saturation_derived_attributes=retained_saturation_derived)
            return result

        except Exception as exc:
            connection_rolled_back = getattr(exc, "connection_rolled_back", None)
            if created_type is not None and grid is not None:
                try:
                    survivors = cls._find_named_contents(grid, transformer_name, "ElmTr2")
                except Exception as lookup_exc:
                    # Cannot prove the element is gone, so keep the type it may reference.
                    return failure(f"{exc} | survivor lookup failed: {lookup_exc}", rolled_back=False,
                                   type_created=True, remaining_type=type_name, item=item)
                if survivors:
                    return failure(str(exc), rolled_back=False, type_created=True, transformer_created=True,
                                   remaining_type=type_name, remaining_transformer=survivors[0].GetFullName(),
                                   item=item)
                if connection_rolled_back is False:
                    # The element or a cubicle survived under another identity; keep the type.
                    return failure(str(exc), rolled_back=False, type_created=True,
                                   remaining_type=type_name, item=item)
            rollback = cls._rollback_equipment_type(
                equipment_folder, created_type, created_type_folder,
                type_name, "TypTr2", "Transformer Types",
            )
            if connection_rolled_back is False:
                rollback["rolled_back"] = False
            return failure(str(exc), **rollback, item=item)

    @classmethod
    def create_evemtbench_line(
        cls,
        voltage_kv: float,
        nominal_frequency_hz: float,
        rated_current_ka: float,
        profile: str,
        length_km: float,
        line_name: str,
        type_name: str,
        bus1_name: str,
        bus2_name: str,
        grid_name: str = "",
        out_of_service: bool = False,
        confirmation: str = "",
        open_digsilent: bool = True,
        _database_loader=None,
        _plan_builder=None,
        _component_label: str = "overhead lines",
        _preview_message: str = "",
    ) -> dict[str, Any]:
        """Preview or create a new EvEMTBench TypLne and connected ElmLne."""
        profile = str(profile or "").strip().lower()
        line_name = str(line_name or "").strip()
        type_name = str(type_name or "").strip()
        first_bus_name = str(bus1_name or "").strip()
        second_bus_name = str(bus2_name or "").strip()
        created_type = None
        created_type_folder = None
        equipment_folder = None
        type_folder = None
        item = None

        def failure(message, **extra):
            result = {
                "success": False,
                "applied": False,
                "type_created": False,
                "line_created": False,
                "message": message,
            }
            result.update(extra)
            return result

        for field_name, value in (
            ("out_of_service", out_of_service),
            ("open_digsilent", open_digsilent),
        ):
            if not isinstance(value, bool):
                return failure(f"{field_name} must be a boolean")

        database_loader = _database_loader or cls._load_evemtbench_line_database
        plan_builder = _plan_builder or cls._evemtbench_line_plan
        try:
            database = database_loader()
        except Exception as exc:
            return failure(str(exc))
        for field_name, value in (
            ("line_name", line_name),
            ("type_name", type_name),
            ("bus1_name", first_bus_name),
            ("bus2_name", second_bus_name),
        ):
            if not value:
                return failure(f"{field_name} must not be empty")
        for field_name, value in (
            ("line_name", line_name),
            ("type_name", type_name),
        ):
            if len(value) > cls._max_loc_name_length:
                return failure(
                    f"{field_name} must be at most "
                    f"{cls._max_loc_name_length} characters"
                )
        if first_bus_name.casefold() == second_bus_name.casefold():
            return failure("Line buses must be different")

        def positive_number(name, value):
            if isinstance(value, bool):
                raise ValueError(f"{name} must be a number")
            try:
                converted = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{name} must be a number") from exc
            if not math.isfinite(converted) or converted <= 0:
                raise ValueError(f"{name} must be a finite positive number")
            return converted

        try:
            voltage = positive_number("voltage_kv", voltage_kv)
            nominal_frequency = positive_number(
                "nominal_frequency_hz",
                nominal_frequency_hz,
            )
            rated_current = positive_number(
                "rated_current_ka",
                rated_current_ka,
            )
            line_length = positive_number("length_km", length_km)
        except ValueError as exc:
            return failure(str(exc))
        if nominal_frequency not in database["nominal_frequencies_hz"]:
            return failure("nominal_frequency_hz must be 50 or 60")

        try:
            voltage_class, line_class, item = plan_builder(
                voltage,
                nominal_frequency,
                rated_current,
                profile,
                type_name,
            )
        except Exception as exc:
            return failure(str(exc))
        length_range = line_class["length_km"]
        if not (
            float(length_range["min"])
            <= line_length
            <= float(length_range["max"])
        ):
            return failure(
                f"length_km must be between {length_range['min']:g} and "
                f"{length_range['max']:g} for {voltage_class} kV "
                f"{_component_label}",
                item=item,
            )
        current_guidance = line_class.get("rated_current_guidance_ka")
        if current_guidance and not (
            float(current_guidance["min"])
            <= rated_current
            <= float(current_guidance["max"])
        ):
            return failure(
                f"rated_current_ka must be between "
                f"{current_guidance['min']:g} and "
                f"{current_guidance['max']:g} for {voltage_class} kV "
                "overhead lines",
                item=item,
            )

        confirmation_prefix = (
            f"CREATE {line_name} WITH {type_name} {voltage_class}kV "
            f"{profile} {line_length:g}km {rated_current:g}kA "
            f"{nominal_frequency:g}Hz grid={grid_name or '<active>'} "
            f"buses={bus1_name}->{bus2_name} "
            f"out_of_service={int(bool(out_of_service))}"
        )

        try:
            app = cls._get_application(open_digsilent)
            if app.GetActiveProject() is None:
                raise RuntimeError("No PowerFactory project is active")

            equipment_folder = app.GetProjectFolder("equip")
            if equipment_folder is None:
                raise RuntimeError(
                    "Equipment Type Library is unavailable: "
                    "GetProjectFolder('equip') returned None"
                )
            type_folders = cls._find_named_contents(
                equipment_folder,
                "Line Types",
                "IntPrjfolder",
            )
            if len(type_folders) > 1:
                raise RuntimeError("Multiple Line Types folders were found")
            type_folder = type_folders[0] if type_folders else None
            if cls._find_named_contents(equipment_folder, type_name, "TypLne"):
                raise RuntimeError(f"Line type already exists: {type_name}")

            grid = cls._select_grid(app, grid_name)
            if cls._find_named_contents(grid, line_name, "ElmLne"):
                raise RuntimeError(
                    f"Line already exists in the selected grid: {line_name}"
                )
            first_bus = cls._select_bus(grid, first_bus_name)
            second_bus = cls._select_bus(grid, second_bus_name)
            for label, bus in (("first", first_bus), ("second", second_bus)):
                actual = float(bus.GetAttribute("uknom"))
                if not math.isclose(actual, voltage, rel_tol=1e-9, abs_tol=1e-6):
                    raise RuntimeError(
                        f"{label} bus nominal voltage is {actual:g} kV; "
                        f"expected {voltage_class} kV"
                    )

            required_confirmation = cls._creation_confirmation_token(
                confirmation_prefix,
                {
                    "component": _component_label,
                    "catalog_id": database["catalog_id"],
                    "resolved_item": item,
                    "line_name": line_name,
                    "type_name": type_name,
                    "voltage_kv": voltage,
                    "nominal_frequency_hz": nominal_frequency,
                    "rated_current_ka": rated_current,
                    "profile": profile,
                    "length_km": line_length,
                    "requested_bus1_name": first_bus_name,
                    "requested_bus2_name": second_bus_name,
                    "requested_grid_name": str(grid_name or "").strip(),
                    "resolved_grid": grid.GetFullName(),
                    "resolved_bus1": first_bus.GetFullName(),
                    "resolved_bus2": second_bus.GetFullName(),
                    "out_of_service": bool(out_of_service),
                },
            )

            result = {
                "success": True,
                "applied": False,
                "type_created": False,
                "line_created": False,
                "voltage_class": voltage_class,
                "profile": profile,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "target": {
                    "grid": grid.GetFullName(),
                    "line_name": line_name,
                    "type_name": type_name,
                    "bus1": first_bus.GetFullName(),
                    "bus2": second_bus.GetFullName(),
                    "length_km": line_length,
                    "out_of_service": bool(out_of_service),
                },
                "equipment_folder": (
                    type_folder or equipment_folder
                ).GetFullName(),
                "item": item,
                "confirmation_required": required_confirmation,
                "message": (
                    _preview_message
                    or "Preview only; no line type, grid element, cubicle, or "
                    "switch was created. The profile uses the paper's "
                    "published sequence-parameter percentile, not a geometric "
                    "ULM model."
                ),
            }
            if not confirmation:
                return result
            if confirmation != required_confirmation:
                return failure(
                    f"confirmation must exactly match: {required_confirmation}",
                    item=item,
                )

            if type_folder is None:
                type_folder = equipment_folder.CreateObject(
                    "IntPrjfolder",
                    "Line Types",
                )
                if type_folder is None:
                    raise RuntimeError("Could not create Line Types folder")
                created_type_folder = type_folder

            created_type = type_folder.CreateObject("TypLne", type_name)
            if created_type is None:
                raise RuntimeError(f"Could not create line type: {type_name}")
            if created_type.GetClassName() != "TypLne":
                raise RuntimeError("PowerFactory created an unexpected type class")
            attributes = item["powerfactory_attributes"]
            nameplate = {
                name: attributes[name]
                for name in ("uline", "sline", "frnom")
            }
            electrical = {
                name: value
                for name, value in attributes.items()
                if name not in nameplate
            }
            cls._set_and_verify_attributes(
                created_type,
                nameplate,
                "Line type",
            )
            created_type.WriteChangesToDb()
            cls._verify_attributes(
                created_type,
                nameplate,
                "Line type",
                "after committing nameplate attributes",
            )
            cls._set_and_verify_attributes(
                created_type,
                electrical,
                "Line type",
            )
            created_type.WriteChangesToDb()
            cls._verify_attributes(
                created_type,
                attributes,
                "Line type",
                "after completing line type initialization",
            )
            if str(created_type.GetAttribute("loc_name")) != type_name:
                raise RuntimeError(
                    f"PowerFactory did not retain type name: {type_name}"
                )
            item["full_name"] = created_type.GetFullName()

            _, _, created_line, _ = cls._create_connected_element(
                app,
                "ElmLne",
                "Line",
                line_name,
                (first_bus_name, second_bus_name),
                grid_name,
                attributes={
                    "typ_id": created_type,
                    "dline": line_length,
                    "outserv": int(bool(out_of_service)),
                },
                connection_attributes=("bus1", "bus2"),
            )
            result.update({
                "applied": True,
                "type_created": True,
                "line_created": True,
                "created_type": created_type.GetFullName(),
                "created_line": created_line.GetFullName(),
                "message": (
                    f"Created TypLne '{type_name}' and connected ElmLne "
                    f"'{line_name}'"
                ),
            })
            return result

        except Exception as exc:
            return failure(
                str(exc),
                **cls._rollback_equipment_type(
                    equipment_folder, created_type, created_type_folder,
                    type_name, "TypLne", "Line Types",
                ),
                item=item,
            )

    @classmethod
    def create_evemtbench_cable(
        cls,
        nominal_frequency_hz: float,
        rated_current_ka: float,
        profile: str,
        length_km: float,
        cable_name: str,
        type_name: str,
        bus1_name: str,
        bus2_name: str,
        grid_name: str = "",
        out_of_service: bool = False,
        confirmation: str = "",
        open_digsilent: bool = True,
    ) -> dict[str, Any]:
        """Preview or create a Table 6 cable sequence equivalent."""
        result = cls.create_evemtbench_line(
            20.0,
            nominal_frequency_hz,
            rated_current_ka,
            profile,
            length_km,
            cable_name,
            type_name,
            bus1_name,
            bus2_name,
            grid_name,
            out_of_service,
            confirmation,
            open_digsilent,
            _database_loader=cls._load_evemtbench_cable_database,
            _plan_builder=cls._evemtbench_cable_plan,
            _component_label="underground cables",
            _preview_message=(
                "Preview only; no cable type, grid element, cubicle, or "
                "switch was created. The TypLne uses the paper's published "
                "sequence-parameter percentile, not its geometric ULM model."
            ),
        )
        result["cable_created"] = result.pop("line_created", False)
        if "created_line" in result:
            result["created_cable"] = result.pop("created_line")
        target = result.get("target")
        if isinstance(target, dict) and "line_name" in target:
            target["cable_name"] = target.pop("line_name")
        if result.get("success") and result.get("applied"):
            result["message"] = (
                f"Created TypLne '{type_name}' and connected cable ElmLne "
                f"'{str(cable_name).strip()}'"
            )
        return result

    @classmethod
    def create_evemtbench_external_grid(
        cls,
        voltage_kv: float,
        external_grid_name: str,
        bus_name: str,
        grid_name: str = "",
        seed: int = 0,
        out_of_service: bool = False,
        confirmation: str = "",
        open_digsilent: bool = True,
    ) -> dict[str, Any]:
        """Preview or create a new Table 4 ElmXnet on an existing bus."""
        external_grid_name = str(external_grid_name or "").strip()
        bus_name = str(bus_name or "").strip()

        def failure(message, **extra):
            result = {
                "success": False,
                "applied": False,
                "external_grid_created": False,
                "message": message,
            }
            result.update(extra)
            return result

        for field_name, value in (
            ("out_of_service", out_of_service),
            ("open_digsilent", open_digsilent),
        ):
            if not isinstance(value, bool):
                return failure(f"{field_name} must be a boolean")

        for field_name, value in (
            ("external_grid_name", external_grid_name),
            ("bus_name", bus_name),
        ):
            if not value:
                return failure(f"{field_name} must not be empty")
        if len(external_grid_name) > cls._max_loc_name_length:
            return failure(
                "external_grid_name must be at most "
                f"{cls._max_loc_name_length} characters"
            )
        if isinstance(voltage_kv, bool):
            return failure("voltage_kv must be a number")
        try:
            voltage = float(voltage_kv)
        except (TypeError, ValueError):
            return failure("voltage_kv must be a number")
        if not math.isfinite(voltage) or voltage <= 0:
            return failure("voltage_kv must be a finite positive number")
        if isinstance(seed, bool) or not isinstance(seed, int):
            return failure("seed must be an integer")

        try:
            database = cls._load_evemtbench_external_grid_database()
            voltage_class, item = cls._evemtbench_external_grid_plan(
                voltage,
                external_grid_name,
                seed,
            )
        except Exception as exc:
            return failure(str(exc))

        confirmation_prefix = (
            f"CREATE {external_grid_name} AT {bus_name} "
            f"{voltage:g}kV seed={seed} grid={grid_name or '<active>'} "
            f"out_of_service={int(bool(out_of_service))}"
        )
        creating = False
        try:
            app = cls._get_application(open_digsilent)
            if app.GetActiveProject() is None:
                raise RuntimeError("No PowerFactory project is active")
            grid = cls._select_grid(app, grid_name)
            if cls._find_named_contents(
                grid,
                external_grid_name,
                "ElmXnet",
            ):
                raise RuntimeError(
                    "External grid already exists in the selected grid: "
                    f"{external_grid_name}"
                )
            bus = cls._select_bus(grid, bus_name)
            actual_voltage = float(bus.GetAttribute("uknom"))
            if not math.isclose(
                actual_voltage,
                voltage,
                rel_tol=1e-9,
                abs_tol=1e-6,
            ):
                raise RuntimeError(
                    f"Bus nominal voltage is {actual_voltage:g} kV; "
                    f"expected {voltage:g} kV"
                )

            required_confirmation = cls._creation_confirmation_token(
                confirmation_prefix,
                {
                    "component": "external_grid",
                    "catalog_id": database["catalog_id"],
                    "resolved_item": item,
                    "voltage_kv": voltage,
                    "external_grid_name": external_grid_name,
                    "requested_bus_name": bus_name,
                    "requested_grid_name": str(grid_name or "").strip(),
                    "resolved_grid": grid.GetFullName(),
                    "resolved_bus": bus.GetFullName(),
                    "seed": seed,
                    "out_of_service": bool(out_of_service),
                },
            )

            result = {
                "success": True,
                "applied": False,
                "external_grid_created": False,
                "voltage_class": voltage_class,
                "seed": seed,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "target": {
                    "grid": grid.GetFullName(),
                    "external_grid_name": external_grid_name,
                    "bus": bus.GetFullName(),
                    "out_of_service": bool(out_of_service),
                },
                "item": item,
                "confirmation_required": required_confirmation,
                "message": (
                    "Preview only; no external grid, cubicle, or switch was "
                    "created. Table 4 intervals were sampled reproducibly."
                ),
            }
            if not confirmation:
                return result
            if confirmation != required_confirmation:
                return failure(
                    f"confirmation must exactly match: "
                    f"{required_confirmation}",
                    item=item,
                )

            creating = True
            attributes = {
                **item["powerfactory_attributes"],
                "outserv": int(bool(out_of_service)),
            }
            _, _, created, actual = cls._create_connected_element(
                app,
                "ElmXnet",
                "External grid",
                external_grid_name,
                (bus_name,),
                grid_name,
                attributes=attributes,
                connection_attributes=("bus1",),
            )
            result.update({
                "applied": True,
                "external_grid_created": True,
                "created_external_grid": created.GetFullName(),
                "retained_powerfactory_attributes": actual,
                "message": (
                    f"Created ElmXnet '{external_grid_name}' and connected "
                    f"it to '{bus_name}'"
                ),
            })
            return result
        except Exception as exc:
            message = str(exc)
            extra = {"item": item}
            if creating:
                extra["rolled_back"] = "rolled_back=True" in message
            return failure(message, **extra)

    @classmethod
    def _rollback_evemtbench_grounding(cls, grid, bus, l_created, o_neutral, l_planned):
        """
        Remove the objects of one failed grounding request and list what is left.

        Inputs:
            - grid (object): Selected grid.
            - bus (object): Existing busbar, which stays.
            - l_created (list): Completed elements as (plan entry, element, terminals, connections).
            - o_neutral (object or None): Neutral terminal made by this request.
            - l_planned (list): Plan entries of all elements.

        Outputs:
            - list: Names of planned objects that still exist, or a note that the check failed.
        """
        l_remaining = []
        for d_element, o_element, t_buses, t_connections in reversed(l_created):
            try:
                t_cubicles = tuple(o_element.GetAttribute(s_name) for s_name in t_connections)
            except Exception:
                t_cubicles = ()
            cls._rollback_connected_element(
                grid, t_buses, o_element, t_cubicles, d_element["class_name"], d_element["name"])
        if o_neutral is not None:
            try:
                o_neutral.Delete()
            except Exception:
                pass
        try:
            for d_element in l_planned:
                if cls._find_named_contents(grid, d_element["name"], d_element["class_name"]):
                    l_remaining.append(f"{d_element['name']}.{d_element['class_name']}")
            s_cubicle = cls._generated_cubicle_names(l_planned[-1]["name"], 2)[0]
            if cls._find_named_contents(bus, s_cubicle, "StaCubic"):
                l_remaining.append(f"{s_cubicle}.StaCubic")
        except Exception:
            l_remaining.append("rollback verification failed")
        return l_remaining

    @classmethod
    def create_evemtbench_grounding(
        cls,
        voltage_kv: float,
        grounding_type: str,
        grounding_name: str,
        bus_name: str,
        grid_name: str = "",
        seed: int = 0,
        capacitive_earth_current_a: Optional[float] = None,
        grounding_resistance_ohm: Optional[float] = None,
        coil_tuning_a: Optional[float] = None,
        resistive_share_pct: Optional[float] = None,
        out_of_service: bool = True,
        confirmation: str = "",
        open_digsilent: bool = True,
    ) -> dict[str, Any]:
        """
        Preview or create a Table 16 neutral grounding on an existing 20 or 110 kV busbar.

        Inputs:
            - voltage_kv (float): Nominal voltage of the busbar in kV, 20 or 110.
            - grounding_type (str): solid, resistive or resonant.
            - grounding_name (str): Name of the ElmNec, at most 31 characters.
            - bus_name (str): Existing busbar in the selected grid.
            - grid_name (str): Grid name. Empty selects the only active grid.
            - seed (int): Seed for values that are not given.
            - capacitive_earth_current_a (float or None): I_CE in A, required for resonant.
            - grounding_resistance_ohm (float or None): Explicit value for solid or resistive.
            - coil_tuning_a (float or None): Explicit tuning current in A for resonant.
            - resistive_share_pct (float or None): Explicit resistive share in percent for resonant.
            - out_of_service (bool): Create the elements out of service, the default.
            - confirmation (str): Empty for the preview, then the exact returned text.
            - open_digsilent (bool): Show the PowerFactory window.

        Outputs:
            - dict: Preview, creation result or failure with the rollback state.

        Notes:
            - Existing elements are never changed. Other earthed star points are listed in the preview.
        """
        s_name = str(grounding_name or "").strip()
        s_bus = str(bus_name or "").strip()
        s_type = str(grounding_type or "").strip().lower()

        def failure(message, **extra):
            return {"success": False, "applied": False, "grounding_created": False, "message": message, **extra}

        for s_field, value in (("out_of_service", out_of_service), ("open_digsilent", open_digsilent)):
            if not isinstance(value, bool):
                return failure(f"{s_field} must be a boolean")
        for s_field, value in (("grounding_name", s_name), ("bus_name", s_bus)):
            if not value:
                return failure(f"{s_field} must not be empty")
        i_max_length = cls._max_loc_name_length - len(" Resistor")
        if len(s_name) > i_max_length:
            return failure(f"grounding_name must be at most {i_max_length} characters")
        if isinstance(voltage_kv, bool) or not isinstance(voltage_kv, (int, float)):
            return failure("voltage_kv must be a number")
        if isinstance(seed, bool) or not isinstance(seed, int):
            return failure("seed must be an integer")
        f_voltage_kv = float(voltage_kv)
        try:
            d_database = cls._load_evemtbench_grounding_database()
            s_class, d_item = cls._evemtbench_grounding_plan(
                f_voltage_kv, s_type, s_name, seed, capacitive_earth_current_a, grounding_resistance_ohm,
                coil_tuning_a, resistive_share_pct,
            )
        except Exception as exc:
            return failure(str(exc))

        l_planned = d_item["powerfactory_elements"]
        l_created = []
        o_neutral = None
        b_creating = False
        grid = bus = None
        try:
            app = cls._get_application(open_digsilent)
            if app.GetActiveProject() is None:
                raise RuntimeError("No PowerFactory project is active")
            grid = cls._select_grid(app, grid_name)
            bus = cls._select_bus(grid, s_bus)
            f_bus_kv = float(bus.GetAttribute("uknom"))
            if not math.isclose(f_bus_kv, f_voltage_kv, rel_tol=1e-9, abs_tol=1e-6):
                raise RuntimeError(f"Bus nominal voltage is {f_bus_kv:g} kV; expected {f_voltage_kv:g} kV")
            i_technology = bus.GetAttribute("phtech")
            if i_technology not in (0, 1):
                raise RuntimeError(f"Bus must have three phases, but its phase technology phtech is {i_technology}")
            f_frequency_hz = float(grid.GetAttribute("frnom"))
            if f_frequency_hz not in (50.0, 60.0):
                raise RuntimeError(f"Grid frequency must be 50 or 60 Hz, but it is {f_frequency_hz:g} Hz")
            for d_element in l_planned:
                if cls._find_named_contents(grid, d_element["name"], d_element["class_name"]):
                    raise RuntimeError(
                        f"{d_element['class_name']} already exists in the selected grid: {d_element['name']}")
            s_cubicle = cls._generated_cubicle_names(s_name, 2)[0]
            if cls._find_named_contents(bus, s_cubicle, "StaCubic"):
                raise RuntimeError(f"Cubicle already exists on bus: {s_cubicle}")
            l_earthed, l_unread = cls._other_star_points(app, f_voltage_kv)
            l_warnings = []
            if s_type != "solid" and l_earthed:
                l_warnings.append(
                    f"{len(l_earthed)} other star points at {f_voltage_kv:g} kV are earthed. If they are connected to "
                    f"this network, they bypass the {s_type} grounding. This tool does not change them."
                )
            if s_type != "solid" and l_unread:
                l_warnings.append(
                    f"The earthing of {len(l_unread)} other elements at {f_voltage_kv:g} kV was not read. "
                    "Check them by hand."
                )

            s_required = cls._creation_confirmation_token(
                f"CREATE {s_type} GROUNDING {s_name} AT {s_bus} {f_voltage_kv:g}kV seed={seed} "
                f"grid={grid_name or '<active>'} out_of_service={int(out_of_service)}",
                {
                    "component": "grounding",
                    "catalog_id": d_database["catalog_id"],
                    "resolved_item": d_item,
                    "seed": seed,
                    "nominal_frequency_hz": f_frequency_hz,
                    "requested_bus_name": s_bus,
                    "requested_grid_name": str(grid_name or "").strip(),
                    "resolved_grid": grid.GetFullName(),
                    "resolved_bus": bus.GetFullName(),
                    "other_earthed_star_points": l_earthed,
                    "star_points_not_read": l_unread,
                    "out_of_service": out_of_service,
                },
            )
            d_result = {
                "success": True,
                "applied": False,
                "grounding_created": False,
                "voltage_class": s_class,
                "seed": seed,
                "catalog_id": d_database["catalog_id"],
                "source": d_database["source"],
                "affiliation": d_database["affiliation"],
                "target": {
                    "grid": grid.GetFullName(),
                    "grounding_name": s_name,
                    "bus": bus.GetFullName(),
                    "nominal_frequency_hz": f_frequency_hz,
                    "out_of_service": out_of_service,
                },
                "item": d_item,
                "other_earthed_star_points": l_earthed,
                "star_points_not_read": l_unread,
                "warnings": l_warnings,
                "confirmation_required": s_required,
                "message": "Preview only; no grounding element, terminal, cubicle or switch was created.",
            }
            if not confirmation:
                return d_result
            if confirmation != s_required:
                return failure(f"confirmation must exactly match: {s_required}", item=d_item, warnings=l_warnings)

            b_creating = True
            d_terminal = l_planned[0]
            s_neutral = d_terminal["name"]
            o_neutral = grid.CreateObject("ElmTerm", s_neutral)
            if o_neutral is None:
                raise RuntimeError(f"Could not create neutral terminal: {s_neutral}")
            d_retained = {
                "neutral_terminal": cls._set_and_verify_attributes(
                    o_neutral, d_terminal["attributes"], "Neutral terminal"),
            }
            if str(o_neutral.GetAttribute("loc_name")) != s_neutral:
                raise RuntimeError("PowerFactory did not retain the neutral terminal name")
            # The earthing element comes last, so the busbar is only touched once the neutral side is complete.
            for d_element in l_planned[1:]:
                b_nec = d_element["class_name"] == "ElmNec"
                t_connections = ("bus1", "bus1n") if b_nec else ("bus1",)
                s_label = d_element["role"].replace("_", " ").capitalize()
                _, t_buses, o_element, _ = cls._create_connected_element(
                    app,
                    d_element["class_name"],
                    s_label,
                    d_element["name"],
                    (s_bus, s_neutral) if b_nec else (s_neutral,),
                    grid_name,
                    attributes={**d_element["attributes"], "outserv": int(out_of_service)},
                    connection_attributes=t_connections,
                    start_out_of_service=True,
                    structural_attributes=d_element["structural_attributes"],
                )
                l_created.append((d_element, o_element, t_buses, t_connections))
                d_retained[d_element["role"]] = cls._verify_attributes(
                    o_element,
                    {**d_element["structural_attributes"], **d_element["attributes"],
                     **d_element["required_native_state"], "outserv": int(out_of_service)},
                    s_label,
                    "after completing the element",
                )
            d_result.update({
                "applied": True,
                "grounding_created": True,
                "created_elements": {
                    "neutral_terminal": o_neutral.GetFullName(),
                    **{d_element["role"]: o_element.GetFullName() for d_element, o_element, _, _ in l_created},
                },
                "retained_powerfactory_attributes": d_retained,
                "message": f"Created {s_type} grounding '{s_name}' on '{s_bus}'",
            })
            if out_of_service:
                d_result["message"] += (
                    ". Switch the ElmNec and every ElmVac into service together, otherwise the neutral is not earthed"
                )
            return d_result
        except Exception as exc:
            if not b_creating:
                return failure(str(exc), item=d_item)
            l_remaining = cls._rollback_evemtbench_grounding(grid, bus, l_created, o_neutral, l_planned)
            return failure(
                str(exc),
                item=d_item,
                rolled_back=not l_remaining and getattr(exc, "connection_rolled_back", None) is not False,
                remaining_objects=l_remaining,
            )

    @classmethod
    def create_evemtbench_load(
        cls,
        voltage_kv: float,
        load_name: str,
        bus_name: str,
        grid_name: str = "",
        seed: int = 0,
        out_of_service: bool = False,
        confirmation: str = "",
        open_digsilent: bool = True,
        load_model: str = "constant_power",
        type_name: str = "",
    ) -> dict[str, Any]:
        """Preview or create a seeded Table 5 ElmLod."""
        load_name = str(load_name or "").strip()
        bus_name = str(bus_name or "").strip()
        created_type = created_type_folder = equipment_folder = type_folder = None

        def failure(message, **extra):
            result = {
                "success": False,
                "applied": False,
                "load_created": False,
                "message": message,
            }
            result.update(extra)
            return result

        for field_name, value in (
            ("out_of_service", out_of_service),
            ("open_digsilent", open_digsilent),
        ):
            if not isinstance(value, bool):
                return failure(f"{field_name} must be a boolean")

        if load_model not in ("constant_power", "zip", "zip_rms"):
            return failure("load_model must be constant_power, zip or zip_rms")
        if not isinstance(type_name, str):
            return failure("type_name must be a string")
        type_name = type_name.strip()
        if load_model in ("zip", "zip_rms") and (not type_name or len(type_name) > cls._max_loc_name_length):
            return failure(f"ZIP type_name must contain 1 to {cls._max_loc_name_length} characters")
        if load_model == "constant_power" and type_name:
            return failure("type_name is only supported for load_model=zip or zip_rms")

        for field_name, value in (
            ("load_name", load_name),
            ("bus_name", bus_name),
        ):
            if not value:
                return failure(f"{field_name} must not be empty")
        if len(load_name) > cls._max_loc_name_length:
            return failure(
                "load_name must be at most "
                f"{cls._max_loc_name_length} characters"
            )
        if isinstance(voltage_kv, bool):
            return failure("voltage_kv must be a number")
        try:
            voltage = float(voltage_kv)
        except (TypeError, ValueError):
            return failure("voltage_kv must be a number")
        if not math.isfinite(voltage) or voltage <= 0:
            return failure("voltage_kv must be a finite positive number")
        if isinstance(seed, bool) or not isinstance(seed, int):
            return failure("seed must be an integer")

        try:
            database = cls._load_evemtbench_load_database()
            voltage_class, item = cls._evemtbench_load_plan(
                voltage,
                load_name,
                seed,
                load_model,
            )
        except Exception as exc:
            return failure(str(exc))

        confirmation_prefix = (
            f"CREATE {load_name} AT {bus_name} "
            f"{voltage:g}kV seed={seed} grid={grid_name or '<active>'} "
            f"out_of_service={int(bool(out_of_service))}"
        )
        creating = False
        try:
            app = cls._get_application(open_digsilent)
            if app.GetActiveProject() is None:
                raise RuntimeError("No PowerFactory project is active")
            if load_model in ("zip", "zip_rms"):
                equipment_folder = app.GetProjectFolder("equip")
                if equipment_folder is None:
                    raise RuntimeError("Equipment Type Library is unavailable")
                folders = cls._find_named_contents(equipment_folder, "Load Types", "IntPrjfolder")
                if len(folders) > 1:
                    raise RuntimeError("Multiple Load Types folders were found")
                type_folder = folders[0] if folders else None
                if cls._find_named_contents(equipment_folder, type_name, "TypLod"):
                    raise RuntimeError(f"Load type already exists: {type_name}")
                item["type_destination"] = {
                    "equipment_folder": equipment_folder.GetFullName(),
                    "load_types_folder": type_folder.GetFullName() if type_folder else None,
                    "create_folder": type_folder is None,
                    "type_name": type_name,
                }
            grid = cls._select_grid(app, grid_name)
            if load_model == "zip_rms":
                try:
                    frequency = float(grid.GetAttribute("frnom"))
                except (TypeError, ValueError, AttributeError, OverflowError):
                    raise RuntimeError("zip_rms requires a 50 Hz destination grid; no grid settings were changed") from None
                if not math.isfinite(frequency) or frequency != 50.0:
                    raise RuntimeError("zip_rms requires a 50 Hz destination grid; no grid settings were changed")
                item["resolved_grid_frequency_hz"] = frequency
            if cls._find_named_contents(grid, load_name, "ElmLod"):
                raise RuntimeError(
                    "Load already exists in the selected grid: " + load_name
                )
            bus = cls._select_bus(grid, bus_name)
            actual_voltage = float(bus.GetAttribute("uknom"))
            if not math.isclose(
                actual_voltage,
                voltage,
                rel_tol=1e-9,
                abs_tol=1e-6,
            ):
                raise RuntimeError(
                    f"Bus nominal voltage is {actual_voltage:g} kV; "
                    f"expected {voltage:g} kV"
                )

            required_confirmation = cls._creation_confirmation_token(
                confirmation_prefix,
                {
                    "component": "load",
                    "load_model": load_model,
                    "type_name": type_name,
                    "catalog_id": database["catalog_id"],
                    "resolved_item": item,
                    "voltage_kv": voltage,
                    "load_name": load_name,
                    "requested_bus_name": bus_name,
                    "requested_grid_name": str(grid_name or "").strip(),
                    "resolved_grid": grid.GetFullName(),
                    "resolved_bus": bus.GetFullName(),
                    "seed": seed,
                    "out_of_service": bool(out_of_service),
                },
            )

            result = {
                "success": True,
                "applied": False,
                "load_created": False,
                "type_created": False,
                "load_model": load_model,
                "voltage_class": voltage_class,
                "seed": seed,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "target": {
                    "grid": grid.GetFullName(),
                    "load_name": load_name,
                    "bus": bus.GetFullName(),
                    "out_of_service": bool(out_of_service),
                },
                "item": item,
                "confirmation_required": required_confirmation,
                "message": (
                    "Preview only; no type, load, cubicle, or switch was created. "
                    "Table 5 power intervals were sampled reproducibly."
                ),
            }
            if not confirmation:
                return result
            if confirmation != required_confirmation:
                return failure(
                    "confirmation must exactly match: "
                    + required_confirmation,
                    item=item,
                )

            creating = True
            retained_type = retained_derived = None
            if load_model in ("zip", "zip_rms"):
                if type_folder is None:
                    type_folder = equipment_folder.CreateObject("IntPrjfolder", "Load Types")
                    if type_folder is None:
                        raise RuntimeError("Could not create Load Types folder")
                    created_type_folder = type_folder
                created_type = type_folder.CreateObject("TypLod", type_name)
                if created_type is None:
                    raise RuntimeError(f"Could not create load type: {type_name}")
                if created_type.GetClassName() != "TypLod":
                    raise RuntimeError("PowerFactory created an unexpected type class")
                # Native assignment matches the Lab PC write/readback validation.
                for attribute, value in item["type_attributes"].items():
                    setattr(created_type, attribute, value)
                    cls._verify_attributes(created_type, {attribute: value}, "ZIP load type")
                created_type.WriteChangesToDb()
                retained_type = cls._verify_attributes(
                    created_type, item["type_attributes"], "ZIP load type", "after database write")
                retained_derived = cls._verify_attributes(
                    created_type, item["derived_type_attributes"], "ZIP load type", "derived coefficients")
                if str(created_type.GetAttribute("loc_name")) != type_name:
                    raise RuntimeError("PowerFactory did not retain the load type name")
            attributes = {
                **item["powerfactory_attributes"],
                "outserv": int(bool(out_of_service)),
            }
            if created_type is not None:
                attributes["typ_id"] = created_type
            _, _, created, actual = cls._create_connected_element(
                app,
                "ElmLod",
                "Load",
                load_name,
                (bus_name,),
                grid_name,
                attributes=attributes,
                connection_attributes=("bus1",),
            )
            result.update({
                "applied": True,
                "load_created": True,
                "created_load": created.GetFullName(),
                "retained_powerfactory_attributes": actual,
                "message": (
                    f"Created ElmLod '{load_name}' and connected it to "
                    f"'{bus_name}'"
                ),
            })
            if created_type is not None:
                # Avoid serializing a live PowerFactory DataObject in the response.
                actual["typ_id"] = created_type.GetFullName()
                result.update(type_created=True, created_type=created_type.GetFullName(),
                              retained_type_attributes=retained_type,
                              retained_derived_attributes=retained_derived)
            return result
        except Exception as exc:
            message = str(exc)
            extra = {"item": item}
            if creating:
                extra["rolled_back"] = "rolled_back=True" in message
            if load_model in ("zip", "zip_rms"):
                # Never remove a type still referenced by a failed element rollback.
                survivors = cls._find_named_contents(grid, load_name, "ElmLod") if creating else []
                if survivors:
                    extra.update(rolled_back=False, type_created=created_type is not None,
                                 remaining_type=type_name if created_type is not None else None,
                                 remaining_load=survivors[0].GetFullName())
                else:
                    rollback = cls._rollback_equipment_type(
                        equipment_folder, created_type, created_type_folder,
                        type_name, "TypLod", "Load Types")
                    if rollback["rolled_back"] is None:
                        rollback.pop("rolled_back")
                    extra.update(rollback)
            return failure(message, **extra)

    @classmethod
    def create_evemtbench_synchronous_machine(
        cls,
        machine_type: str,
        rated_power_mva: float,
        machine_name: str,
        type_name: str,
        bus_name: str,
        grid_name: str = "",
        seed: int = 0,
        active_power_mw: float = 0.0,
        reactive_power_mvar: float = 0.0,
        out_of_service: bool = False,
        confirmation: str = "",
        open_digsilent: bool = True,
    ) -> dict[str, Any]:
        """Preview or create a seeded round-rotor TypSym and ElmSym."""
        machine_type = str(machine_type or "").strip().lower()
        machine_name = str(machine_name or "").strip()
        type_name = str(type_name or "").strip()
        bus_name = str(bus_name or "").strip()
        created_type = None
        created_type_folder = None
        equipment_folder = None
        item = None

        def failure(message, **extra):
            result = {
                "success": False,
                "applied": False,
                "type_created": False,
                "machine_created": False,
                "message": message,
            }
            result.update(extra)
            return result

        for field_name, value in (
            ("out_of_service", out_of_service),
            ("open_digsilent", open_digsilent),
        ):
            if not isinstance(value, bool):
                return failure(f"{field_name} must be a boolean")

        for field_name, value in (
            ("machine_name", machine_name),
            ("type_name", type_name),
            ("bus_name", bus_name),
        ):
            if not value:
                return failure(f"{field_name} must not be empty")
        for field_name, value in (
            ("machine_name", machine_name),
            ("type_name", type_name),
        ):
            if len(value) > cls._max_loc_name_length:
                return failure(
                    f"{field_name} must be at most "
                    f"{cls._max_loc_name_length} characters"
                )
        if isinstance(seed, bool) or not isinstance(seed, int):
            return failure("seed must be an integer")

        numbers = {}
        for field_name, value in (
            ("rated_power_mva", rated_power_mva),
            ("active_power_mw", active_power_mw),
            ("reactive_power_mvar", reactive_power_mvar),
        ):
            if isinstance(value, bool):
                return failure(f"{field_name} must be a number")
            try:
                number = float(value)
            except (TypeError, ValueError):
                return failure(f"{field_name} must be a number")
            if not math.isfinite(number):
                return failure(f"{field_name} must be finite")
            numbers[field_name] = number
        rated_power = numbers["rated_power_mva"]
        active_power = numbers["active_power_mw"]
        reactive_power = numbers["reactive_power_mvar"]
        if rated_power <= 0:
            return failure("rated_power_mva must be positive")
        if active_power < 0:
            return failure("active_power_mw must be non-negative")

        try:
            database = cls._load_evemtbench_synchronous_machine_database()
            item = cls._evemtbench_synchronous_machine_plan(
                machine_type,
                rated_power,
                type_name,
                seed,
            )
        except Exception as exc:
            return failure(str(exc))

        source_parameters = item["parameters"]
        if math.hypot(active_power, reactive_power) > rated_power + 1e-9:
            return failure(
                "The requested active/reactive operating point exceeds "
                "rated_power_mva",
                item=item,
            )
        reactive_min = (
            float(source_parameters["reactive_power_min_pu"])
            * rated_power
        )
        reactive_max = (
            float(source_parameters["reactive_power_max_pu"])
            * rated_power
        )
        if not reactive_min <= reactive_power <= reactive_max:
            return failure(
                "reactive_power_mvar must be between "
                f"{reactive_min:g} and {reactive_max:g} for this type",
                item=item,
            )

        rated_voltage = float(source_parameters["rated_voltage_kv"])
        confirmation_prefix = (
            f"CREATE {machine_name} WITH {type_name} {machine_type} "
            f"{rated_power:g}MVA {rated_voltage:g}kV seed={seed} "
            f"grid={grid_name or '<active>'} bus={bus_name} "
            f"p={active_power:g}MW q={reactive_power:g}Mvar "
            f"out_of_service={int(bool(out_of_service))}"
        )
        try:
            app = cls._get_application(open_digsilent)
            if app.GetActiveProject() is None:
                raise RuntimeError("No PowerFactory project is active")

            equipment_folder = app.GetProjectFolder("equip")
            if equipment_folder is None:
                raise RuntimeError(
                    "Equipment Type Library is unavailable: "
                    "GetProjectFolder('equip') returned None"
                )
            type_folders = cls._find_named_contents(
                equipment_folder,
                "Generator Types",
                "IntPrjfolder",
            )
            if len(type_folders) > 1:
                raise RuntimeError("Multiple Generator Types folders were found")
            type_folder = type_folders[0] if type_folders else None
            if cls._find_named_contents(
                equipment_folder,
                type_name,
                "TypSym",
            ):
                raise RuntimeError(
                    f"Synchronous-machine type already exists: {type_name}"
                )

            grid = cls._select_grid(app, grid_name)
            if cls._find_named_contents(grid, machine_name, "ElmSym"):
                raise RuntimeError(
                    "Synchronous machine already exists in the selected "
                    f"grid: {machine_name}"
                )
            bus = cls._select_bus(grid, bus_name)
            actual_voltage = float(bus.GetAttribute("uknom"))
            if not math.isclose(
                actual_voltage,
                rated_voltage,
                rel_tol=1e-9,
                abs_tol=1e-6,
            ):
                raise RuntimeError(
                    f"Bus nominal voltage is {actual_voltage:g} kV; "
                    f"expected {rated_voltage:g} kV for a "
                    f"{rated_power:g} MVA {machine_type} machine"
                )

            required_confirmation = cls._creation_confirmation_token(
                confirmation_prefix,
                {
                    "component": "synchronous_machine",
                    "catalog_id": database["catalog_id"],
                    "resolved_item": item,
                    "machine_type": machine_type,
                    "rated_power_mva": rated_power,
                    "rated_voltage_kv": rated_voltage,
                    "machine_name": machine_name,
                    "type_name": type_name,
                    "requested_bus_name": bus_name,
                    "requested_grid_name": str(grid_name or "").strip(),
                    "resolved_grid": grid.GetFullName(),
                    "resolved_bus": bus.GetFullName(),
                    "seed": seed,
                    "active_power_mw": active_power,
                    "reactive_power_mvar": reactive_power,
                    "out_of_service": bool(out_of_service),
                },
            )

            result = {
                "success": True,
                "applied": False,
                "type_created": False,
                "machine_created": False,
                "machine_type": machine_type,
                "seed": seed,
                "catalog_id": database["catalog_id"],
                "source": database["source"],
                "affiliation": database["affiliation"],
                "target": {
                    "grid": grid.GetFullName(),
                    "machine_name": machine_name,
                    "type_name": type_name,
                    "bus": bus.GetFullName(),
                    "active_power_mw": active_power,
                    "reactive_power_mvar": reactive_power,
                    "out_of_service": bool(out_of_service),
                },
                "equipment_folder": (
                    type_folder or equipment_folder
                ).GetFullName(),
                "item": item,
                "confirmation_required": required_confirmation,
                "message": (
                    "Preview only; no synchronous-machine type, grid "
                    "element, cubicle, or switch was created. Table 13 "
                    "ranges were sampled reproducibly."
                ),
            }
            if not confirmation:
                return result
            if confirmation != required_confirmation:
                return failure(
                    "confirmation must exactly match: "
                    + required_confirmation,
                    item=item,
                )

            if type_folder is None:
                type_folder = equipment_folder.CreateObject(
                    "IntPrjfolder",
                    "Generator Types",
                )
                if type_folder is None:
                    raise RuntimeError("Could not create Generator Types folder")
                created_type_folder = type_folder

            created_type = type_folder.CreateObject("TypSym", type_name)
            if created_type is None:
                raise RuntimeError(
                    f"Could not create synchronous-machine type: {type_name}"
                )
            if created_type.GetClassName() != "TypSym":
                raise RuntimeError("PowerFactory created an unexpected type class")

            attributes = item["powerfactory_attributes"]
            structural = {"iturbo": attributes["iturbo"]}
            nameplate = {
                name: attributes[name]
                for name in ("sgn", "ugn", "cosn")
            }
            electrical = {
                name: value
                for name, value in attributes.items()
                if name not in structural and name not in nameplate
            }
            for values, stage in (
                (structural, "rotor-mode"),
                (nameplate, "nameplate"),
                (electrical, "electrical"),
            ):
                cls._set_and_verify_attributes(
                    created_type,
                    values,
                    "Synchronous-machine type",
                )
                created_type.WriteChangesToDb()
                cls._verify_attributes(
                    created_type,
                    values,
                    "Synchronous-machine type",
                    f"after committing {stage} attributes",
                )
            retained_type_attributes = cls._verify_attributes(
                created_type,
                attributes,
                "Synchronous-machine type",
                "after completing type initialization",
            )
            retained_derived_attributes = cls._verify_attributes(
                created_type,
                item["powerfactory_derived_attributes"],
                "Synchronous-machine type",
                "after deriving short-circuit time constants",
            )
            if str(created_type.GetAttribute("loc_name")) != type_name:
                raise RuntimeError(
                    f"PowerFactory did not retain type name: {type_name}"
                )
            item["full_name"] = created_type.GetFullName()

            _, _, created_machine, retained_element_attributes = (
                cls._create_connected_element(
                    app,
                    "ElmSym",
                    "Synchronous machine",
                    machine_name,
                    (bus_name,),
                    grid_name,
                    attributes={
                        "typ_id": created_type,
                        "pgini": active_power,
                        "qgini": reactive_power,
                        "outserv": int(bool(out_of_service)),
                    },
                    connection_attributes=("bus1",),
                )
            )
            result.update({
                "applied": True,
                "type_created": True,
                "machine_created": True,
                "created_type": created_type.GetFullName(),
                "created_machine": created_machine.GetFullName(),
                "retained_type_attributes": retained_type_attributes,
                "retained_derived_attributes": retained_derived_attributes,
                "retained_element_attributes": retained_element_attributes,
                "message": (
                    f"Created TypSym '{type_name}' and connected ElmSym "
                    f"'{machine_name}'"
                ),
            })
            return result

        except Exception as exc:
            return failure(
                str(exc),
                **cls._rollback_equipment_type(
                    equipment_folder, created_type, created_type_folder,
                    type_name, "TypSym", "Generator Types",
                ),
                item=item,
            )
