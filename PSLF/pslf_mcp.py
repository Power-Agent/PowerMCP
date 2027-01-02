import sys
import os
import pandas as pd
import subprocess
from mcp.server.mcpserver import MCPServer as FastMCP
from typing import Dict, List, Optional, Tuple, Any, Union

_repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_repo_root_added = _repo_root not in sys.path
if _repo_root_added:
    sys.path.insert(0, _repo_root)
try:
    from powermcp.sandbox import PathNotAllowed, checked_path
finally:
    if _repo_root_added:
        sys.path.remove(_repo_root)
del _repo_root, _repo_root_added

# Initialize this variable to false and set to true when init_pslf has been run.
_pslf_ready = False
_DEFAULT_PSLF_PYTHON = r"C:\Program Files\GE PSLF\PSLF_PYTHON"

def _load_pslf_api():
    try:
        import PslfPython as Pslf
    except Exception as e:
        raise RuntimeError("Could not import PslfPython: " + repr(e))
    try:
        from PslfPython.core.pslfapis import PslfApis
    except Exception as e:
        raise RuntimeError(
            "Issue importing Pslf Python stuff... Curse GE for changing everything in their API. "
        )
    try:
        from PslfPython.powerflow.case_parameters import CaseParameters
    except Exception as e:
        raise RuntimeError(
            "Issue importing Pslf Python stuff... Curse GE for changing everything in their API. "
        )
    try:
        from PslfPython.powerflow.bus import Bus, Buses
    except Exception as e:
        raise RuntimeError(
            "Issue importing Pslf Python stuff... Curse GE for changing everything in their API. "
        )
    try:
        from PslfPython.powerflow.flox import Flox, Floxs
    except Exception as e:
        raise RuntimeError(
            "Issue importing Pslf Python stuff... Curse GE for changing everything in their API. "
        )
    return locals()


# Initialize MCP server
mcp = FastMCP("PSLF Positive Sequence Load Flow Program")

def _generated_file(name: str) -> str:
    """Preflight a fixed PSLF output in the server working directory."""
    return checked_path(
        os.path.abspath(name),
        purpose=f"generated PSLF output {name}",
        for_write=True,
    )


def _resolve_pslf_lib():
    try:
        from powermcp.config import get_path
        configured_path = get_path("pslf", "python_lib", must_exist=False)
    except Exception:
        configured_path = None
    if configured_path:
        return configured_path
    if os.path.isdir(_DEFAULT_PSLF_PYTHON):
        return _DEFAULT_PSLF_PYTHON
    return None


def _ensure_pslf():
    """Import the PSLF API and initialize the engine exactly once on first use."""
    global _pslf_ready
    if _pslf_ready:
        return
    paths = [
        _resolve_pslf_lib(),
        r"C:\Program Files\GE PSLF",
        r"C:\ProgramData\GE_PSLF",
    ]
    for path in reversed(paths):
        if path and path not in sys.path:
            sys.path.insert(0, path)
    try:
        globals().update(_load_pslf_api())
    except Exception as e:
        raise RuntimeError(
            "Could not import PslfPython. Verify PSLF is installed and "
            "`pslf.python_lib` points to the directory containing the PslfPython package. "
            "Original error: " + repr(e)
        )
    Pslf.init_pslf(working_directory=os.getcwd())
    _pslf_ready = True

@mcp.tool()
def open_case(case: str) -> Dict[str, Any]:
    """
    Open a PSLF case file.
    
    Args:
        case: Filename with .sav extension.
    
    Returns:
        Dict with status and case information
    """
    try:
        case = checked_path(case, purpose="case")
    except PathNotAllowed as exc:
        return {"status": "error", "message": str(exc)}
    try:
        _ensure_pslf()
        case_path = os.path.abspath(case)
        iret = PslfApis.load_case(case_path)
        cp = CaseParameters()
        
        # Get basic case information
        bus_data = cp.nbus
        branch_data = cp.nbrsec + cp.ntran
        gen_data = cp.ngen
        load_data = cp.nload
        shunt_data = cp.nshunt + cp.nsvd
        
        if (iret == 0):
            return {
                'status': 'success',
                'case_info': {
                    'path': case_path,
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        else:
            return {
                'status': 'error unknown'
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }
        
@mcp.tool()
def save_case() -> Dict[str, Any]:
    """
    Save a PSLF case file to temp.sav
    
    Returns:
        Dict with status and case information
    """
    try:
        output_path = _generated_file("temp.sav")
        _ensure_pslf()
        iret = PslfApis.save_case(output_path)
        
        if (iret == 0):
            return {
                'status': 'success'
            }
        else:
            return {
                'status': 'error failed to save case'
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }

@mcp.tool()
def solve_case() -> Dict[str, Any]:
    """
    Solves a powerflow case using PSLF.
    
    Returns:
        Dict with status
    """
    try:
        
        _ensure_pslf()
        iret = PslfApis.solve_case()
        if (iret == 0):
            return {
                'status': 'success',
                'case_info': {
                    'result_code': iret
                }
            }
        elif (iret == -1):
            return {
                'status': 'error case diverged',
                'case_info': {
                    'result_code': iret
                }
            }
        elif (iret == -2):
            return {
                'status': 'error exceeded maximum iterations',
                'case_info': {
                    'result_code': iret
                }
            }
        elif (iret < -2):
            return {
                'status': 'error no swing bus or HVDC error',
                'case_info': {
                    'result_code': iret
                }
            }
        else:
            return {
                'status': 'error unknown',
                'case_info': {
                    'result_code': iret
                }
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }

@mcp.tool()
def add_bus(busnum: int, busname: str, nominalkv: float, type: int = 1) -> Dict[str, Any]:
    """
    Add a new bus to the power system model
    
    Args:
        busnum: A unique identifying integer used as the primary key in the bus database. Is not necessarily consecutive and could be larger than the number of buses in the case.
        busname: A human readable name of the bus no longer than 12 characters in length.
        nominalkv: The nominal voltage of the bus in kilovolts.
        type: An integer flag where 0 = system slack bus, 1 = a load bus, and 2 = a generator bus. (default 1)
    
    Returns:
        Dict with status
    """
    try:
        
        _ensure_pslf()
        iret = PslfApis.add_record(1, 0, busnum, 'type basekv busnam', str(type) + " " + str(nominalkv) + " " + busname)
        cp = CaseParameters()
        
        # Get basic case information
        bus_data = cp.nbus
        branch_data = cp.nbrsec + cp.ntran
        gen_data = cp.ngen
        load_data = cp.nload
        shunt_data = cp.nshunt + cp.nsvd
        
        if (iret == 0):
            return {
                'status': 'success',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 1):
            return {
                'status': 'error insufficient input',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 2):
            return {
                'status': 'error bus number not found when using combination of bus name and voltage',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 3):
            return {
                'status': 'error bus number must be positive',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == -2):
            return {
                'status': 'error bus voltage must be positive',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        else:
            return {
                'status': 'error bus type is out of range',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }

@mcp.tool()
def add_branch(frombus: int, tobus: int, reactance: float, circuit: str = "1 ", resistance: float = 0.0, susceptance: float = 0.0, rating: float = 9999.0, section: int = 1) -> Dict[str, Any]:
    """
    Add a new branch (transmission line, transformer, series capacitor, or series reactor) to the power system model
    
    Args:
        frombus: Integer identifier of the starting terminal Is not necessarily consecutive and could be larger than the number of buses in the case.
        tobus: Integer identifier of the ending terminal Is not necessarily consecutive and could be larger than the number of buses in the case.
        reactance: A float representing the imaginary component of impedance of the transmission line in per unit. Positive is inductive and negative is capacitive. If the user gives a value in Ohms, ask to get a value in per unit.
        circuit: 2 character identifer uniquely identifying the circuit in the case there are multiple circuits. (default "1 ")
        resistance: A float representing the real component of impedance of the transmission line in per unit. (default 0.0)
        susceptance: A float representing the per unit susceptance of the transmission line. (default 0.0)
        rating: The maximum safe rating of the transmission line in MVA (default 9999.0)
        section: An integer that identifies a series element. A series capacitor or series reactor would be an additional section for example a series component with section=2
    
    Returns:
        Dict with status
    """
    try:
        
        _ensure_pslf()
        # determine if it is a transformer or transmission line
        index = PslfApis.bus_internal_index(frombus)
        if (index < 0):
            return {
                'status': 'error from bus does not exist'
            }
        else:
            from_volt = Bus(index).basekv
        index = PslfApis.bus_internal_index(tobus)
        if (index < 0):
            return {
                'status': 'error to bus does not exist'
            }
        else:
            to_volt = Bus(index).basekv
        
        if (from_volt == to_volt):
            # transmission line
            iret = PslfApis.add_record(1, 1, str(frombus) + " " + str(tobus) + " " + circuit + " 1", "st zsecr zsecx bsec rate[0]", "1 " + str(resistance) + " " + str(reactance) + " " + str(susceptance) + " " + str(rating))
        else:
            # 2 winding transformer (tertiary kbus is -1 in the identifier)
            iret = PslfApis.add_record(1, 2, str(frombus) + " " + str(tobus) + " " + circuit + " -1", "tbase st zpsr zpsx rate[0]", "100 1 " + str(resistance) + " " + str(reactance) + " " + str(rating))
        
        cp = CaseParameters()
        
        # Get basic case information
        bus_data = cp.nbus
        branch_data = cp.nbrsec + cp.ntran
        gen_data = cp.ngen
        load_data = cp.nload
        shunt_data = cp.nshunt + cp.nsvd
        
        if (iret == 0):
            return {
                'status': 'success',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 1):
            return {
                'status': 'error insufficient input',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 2):
            return {
                'status': 'error branch bus out of range',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 3):
            return {
                'status': 'error branch bus does not exist',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 4):
            return {
                'status': 'error branch from and to bus are identical',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        else:
            return {
                'status': 'error unknown',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }

@mcp.tool()
def add_generator(bus: int, power_scheduled_mw: float, genid: str = "1 ", power_max: float = 9999.0, reactive_power_max: float = 9999.0, reactive_power_min: float = -9999.0) -> Dict[str, Any]:
    """
    Add a new generator to the case.
    
    Args:
        bus: Integer identifier of the terminal bus of the generator
        power_scheduled_mw: Amount of real power output (in megawatts) scheduled to be generated by the unit.
        genid: 2 character string that uniquely identifies generators when there are multiple units attached to the same bus. (default "1 ")
        power_max: Maximum real power that the generator can output in megawatts. (default 9999.0)
        reactive_power_max: Maximum reactive power that the generator can output in megavars. (default 9999.0)
        reactive_power_min: Minimum reactive power that the generator can output in megavars. Should be a negative number. If positive, change the input to be negative. (default -9999.0)
    
    Returns:
        Dict with status
    """
    try:
        
        _ensure_pslf()
        iret = PslfApis.add_record(1, 3, str(bus) + " " + str(genid), "st mbase pgen pmax qmax qmin", "1 100 " + str(power_scheduled_mw) + " " + str(power_max) + " " + str(reactive_power_max) + " " + str(reactive_power_min))
        
        cp = CaseParameters()
        
        # Get basic case information
        bus_data = cp.nbus
        branch_data = cp.nbrsec + cp.ntran
        gen_data = cp.ngen
        load_data = cp.nload
        shunt_data = cp.nshunt + cp.nsvd
        
        if (iret == 0):
            return {
                'status': 'success',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 1):
            return {
                'status': 'error insufficient input',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 2):
            return {
                'status': 'error generator bus out of range',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        else:
            return {
                'status': 'error generator bus does not exist',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }
        
@mcp.tool()
def add_load(bus: int, real_power: float, reactive_power: float, loadid: str = "1 ") -> Dict[str, Any]:
    """
    Add a new load to the case.
    
    Args:
        bus: Integer identifier of the bus the load is located at
        real_power: Amount of real power consumed by the load in megawatts. If user gives a per unit value, multiply by the system base MVA of 100 to get the quantity in megawatts.
        reactive_power: Amount of reactive power consumed by the load in megawatts. Inductive loads are positive and capacitive loads are negative. If the user does not specify inductive, capacitive, or provide the sign explicitly, assume the load is inductive.  If user gives a per unit value, multiply by the system base MVA of 100 to get the quantity in megavars.
        loadid: 2 character string that uniquely identifies the load when there are multiple loads attached to the same bus. (default "1 ")
    
    Returns:
        Dict with status
    """
    try:
        
        _ensure_pslf()
        iret = PslfApis.add_record(1, 4, str(bus) + " " + loadid, "st p q", "1 " + str(real_power) + " " + str(reactive_power))
        
        cp = CaseParameters()
        
        # Get basic case information
        bus_data = cp.nbus
        branch_data = cp.nbrsec + cp.ntran
        gen_data = cp.ngen
        load_data = cp.nload
        shunt_data = cp.nshunt + cp.nsvd
        
        if (iret == 0):
            return {
                'status': 'success',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 1):
            return {
                'status': 'error insufficient input',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 2):
            return {
                'status': 'error load bus out of range',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        else:
            return {
                'status': 'error load bus does not exist',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }
        
@mcp.tool()
def add_shunt(bus: int, reactive_power: float, variable_flag: int = 0, reactive_max: float = 0.0, reactive_min: float = 0.0, shuntid: str = "1 ") -> Dict[str, Any]:
    """
    Add a new fixed or variable shunt to the case.
    
    Args:
        bus: Integer identifier of the bus the shunt is located at        
        reactive_power: Amount of reactive power (in per unit) injected or absorbed by the shunt. Injections (capacitive) is positive and absorptions (inductive) is negative. If the user does not specify inductive, capacitive, or provide the sign explicitly, assume the shunt is an injection (capacitive). If the user specifies MVAR, divide by the system base MVA of 100 to get the value in per unit.
        variable_flag: 0 if shunt is fixed output and cannot change. 1 if shunt is continuously variable (SVC/STATCOM). (default 0)
        reactive_max: Only used when variable_flag = 1. Numeric value representing the maximum injection of a variable shunt in MVAR. (default 0.0)
        reactive_min: Only used when variable_flag = 1. Numeric value representing the minimum output (maximum absorbtion) of a variable shunt in MVAR. (default 0.0)
        shuntid: 2 character string that uniquely identifies the shunt when there are multiple shunts attached to the same bus. (default "1 ")
    
    Returns:
        Dict with status
    """
    try:
        _ensure_pslf()
        if (variable_flag == 0):
            # Fixed shunt
            iret = PslfApis.add_record(1, 5, str(bus) + " " + shuntid, "st b", "1 " + str(reactive_power / 100.0)) # Divide by system base MVA to get in per unit
        else:
            # SVD
            iret = PslfApis.add_record(1, 6, str(bus) + " " + shuntid, "type st b bmax bmin", "2 1 " + str(reactive_power / 100.0) + " " + str(reactive_max / 100.0) + " " + str(reactive_min / 100.0)) # Divide by system base MVA to get in per unit
        
        cp = CaseParameters()
        
        # Get basic case information
        bus_data = cp.nbus
        branch_data = cp.nbrsec + cp.ntran
        gen_data = cp.ngen
        load_data = cp.nload
        shunt_data = cp.nshunt + cp.nsvd
        
        if (iret == 0):
            return {
                'status': 'success',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 1):
            return {
                'status': 'error insufficient input',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        elif (iret == 2):
            return {
                'status': 'error load bus out of range',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
        else:
            return {
                'status': 'error load bus does not exist',
                'case_info': {
                    'num_buses': bus_data if bus_data is not None else 0,
                    'num_branches': branch_data if branch_data is not None else 0,
                    'num_generators': gen_data if gen_data is not None else 0,
                    'num_loads': load_data if load_data is not None else 0,
                    'num_shunts': shunt_data if shunt_data is not None else 0
                }
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }


@mcp.tool()
def get_voltage(bus: int) -> Dict[str, Any]:
    """
    Queries the voltage of a single bus and reports in per unit. If checking multiple buses with thresholds, use get_voltage_violations function instead.
    
    Args:
        bus: Integer identifier of the desired bus to query voltage for.  Is not necessarily consecutive and could be larger than the number of buses in the case.
    
    Returns:
        Dict with status
    """
    try:
        
        _ensure_pslf()
        index = PslfApis.bus_internal_index(bus)

        if (index < 0):
            return {
                'status': 'error bus not found'
            }
        else:
            return {
                'status': 'success',
                'case_info': {
                    'bus_id': str(bus),
                    'bus_name': str(Bus[index].busnam),
                    'base_kv': str(Bus[index].basekv),
                    'voltage_perunit_kv': str(Bus[index].vm),
                    'voltage_kv': str(Bus[index].vm * Bus[index].basekv),
                    'voltage_angle_degrees': str(Bus[index].va)
                }
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }
        
@mcp.tool()
def get_voltage_violations(overvoltage_threshold: float = 1.05, undervoltage_threshold: float = 0.95) -> Dict[str, Any]:
    """
    Queries all bus voltages, compares against a threshold (default +/- 5%), and reports buses with voltage violations. For querying a single bus without thresholds, use get_voltage instead.
    
    Args:
        overvoltage_threshold: A float value representing the maximum tolerable voltage to check for in per unit. If the user provides percent, divide their input by 100 first. (default 1.05)
        undervoltage_threshold: A float value representing the lowest tolerable voltage to check for in per unit. If the user provides percent, divide their input by 100 first. (default 0.95)
    
    Returns:
        Dict with status
    """
    try:
        
        _ensure_pslf()
        bus_count = CaseParameters().nbus
        
        overvoltage = {}
        undervoltage = {}
        for i in range(bus_count):
            if Bus[i].vm > overvoltage_threshold:
                overvoltage.update({
                    'bus_id': str(Bus[i].extnum),
                    'bus_name': Bus[i].busnam,
                    'base_kv': str(Bus[i].basekv),
                    'voltage_perunit_kv': str(Bus[i].vm),
                    'voltage_kv': str(Bus[i].vm * Bus[i].basekv),
                    'voltage_angle_degrees': str(Bus[i].va)})
            elif Bus[i].vm < undervoltage_threshold:
                undervoltage.update({
                    'bus_id': str(Bus[i].extnum),
                    'bus_name': Bus[i].busnam,
                    'base_kv': str(Bus[i].basekv),
                    'voltage_perunit_kv': str(Bus[i].vm),
                    'voltage_kv': str(Bus[i].vm * Bus[i].basekv),
                    'voltage_angle_degrees': str(Bus[i].va)})
        
        if (bus_count <= 0):
            return {
                'status': 'error case not loaded into memory'
            }
        else:
            return {
                'status': 'success',
                'overvoltage': overvoltage,
                'undervoltage': undervoltage
            }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }
        
@mcp.tool()
def get_overload_violations(overload_threshold: float = 1.0) -> Dict[str, Any]:
    """
    Queries a list of branches (transmission lines and transformers) with loading above a threshold (default 100%).
    
    Args:
        overload_threshold: A float value representing the maximum tolerable loading in per unit. (default 1.0) If user gives in percent, divide their input by 100 first.
    
    Returns:
        Dict with status
    """
    try:
        
        _ensure_pslf()
        branch_count = CaseParameters().nbrsec
        if (branch_count <= 0):
            return {
                'status': 'error case not loaded into memory'
            }
            
        iret = PslfApis.calculate_ac_flow(1)
        if (iret != 0) :
            return {
                'status': 'error calculating flox table'
            }
        
        overload = {}
        for i in range(branch_count):
            if getattr(Flox[i], 'pul') > overload_threshold:
                overload.update({
                    'type' : 'transmission_line' if getattr(Flox[i], 'flag') == 0 else 'transformer',
                    'from_bus': getattr(Flox[i], 'from'),
                    'to_bus': getattr(Flox[i], 'to'),
                    'circuit_id': getattr(Flox[i], 'ck'),
                    'percent_loading': getattr(Flox[i], 'pul') * 100})
        
        return {
            'status': 'success',
            'overload': overload
        }
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }
        
@mcp.tool()
def run_contingency_analysis() -> Dict[str, Any]:
    """
    Generates N-1 contingencies, uses SSTOOLS to run all contingencies, and generates a cross tabulated table of results.
    
    Returns:
        Dict with status
    """
    
    try:
        generated = {
            name: _generated_file(name)
            for name in (
                "sstools.sav",
                "cont.otg",
                "control.cntl",
                "runs.cases",
                "output.crf",
                "template.ctab",
                "run.bat",
                "output.xlsx",
            )
        }
    except PathNotAllowed as exc:
        return {"status": "error", "message": str(exc)}

    # Save the case into a temporary file
    try:
        _ensure_pslf()
        iret = PslfApis.save_case(generated["sstools.sav"])
    except Exception as e:
        return {
            'status': 'error unknown',
            'message': str(e)
        }
    
    # Generate a list of N-1 contingencies based on the case stored in the temporary file
    try:
        script_path = os.path.join(os.path.dirname(__file__), "generate-otg.p")
        iret = PslfApis.run_epcl(script_path)
    except Exception as e:
        return {"status": "error generate-otg.p not found", "message": str(e)}
    
    # Generate a list of default criteria to evaluate the case with.
    try:
        with open(generated["control.cntl"], 'w') as f:
            f.write("rating  1 2\n")
            f.write("monitor voltage   area      1   999    1  999  0.95 1.05    0.90  1.10   0.07  0.0     0.0\n")
            f.write("monitor flows     area      1   999    1  999   0.0	   30.0		100.0		1	2\n")
            f.write("monitor interface           1   999	100.0		1	2\n")
            f.write("monitor svd       area      1   999    1   999\n")
            f.write("monitor load      area      1   999\n")
            f.write("monitor gens      area      1   999    1\n")
            f.write("monitor           area      1   999\n")
            f.write("LTC      1 0\n")
            f.write("SVD      1 0\n")
            f.write("PAR      1 0\n")
            f.write("dctap    1 0\n")
            f.write("area     0 0\n")
        
        
    except Exception as e:
        return {"status": "error creating control.cntl", "message": str(e)}
    
    # Generate the batch contingency run.
    try:
        with open(generated["runs.cases"], 'w') as f:
            f.write('CASE "output" 0\n')
            f.write('{\n')
            f.write('SAV "sstools.sav"\n')
            f.write('OTG "cont.otg"\n')
            f.write('CNTL "control.cntl"\n')
            f.write('OUTPUT "output.crf"\n')
            f.write('}\n')
        
        
    except Exception as e:
        return {"status": "error creating runs.cases", "message": str(e)}
        
    # Run the batch of contingencies
    try:
        iret = PslfApis.run_sstools(generated["runs.cases"])
        
    except Exception as e:
        return {"status": "error running SSTOOLS", "message": str(e)}
        
    # Generate the ProvisoHD batch data file
    try:
        with open(generated["template.ctab"], 'w') as f:
            f.write('runtype "cont-process"\n')
            f.write('report 1\n')
            f.write('postproc 2\n')
            f.write('ratingunits 0\n')
            f.write(f'"{generated["output.crf"]}" "{generated["output.xlsx"]}"\n')
            f.write('end\n')
        
    except Exception as e:
        return {"status": "error creating template.ctab", "message": str(e)}
        
        
    # Generate a ProvisoHD call
    try:
        with open(generated["run.bat"], 'w') as f:
            f.write('@SET ctab=%cd%\\template.ctab\n')
            f.write('cd "C:\\Program Files (x86)\\ProvisoHD\\Release"\n')
            f.write('@SET CURRENTDIR=C:\\Program Files (x86)\\ProvisoHD\\Release\n')
            f.write('@SET CLAZZPATH=%CURRENTDIR%\\dist\\ProvisioPlotting.jar;%CURRENTDIR%\\dist\\ProvisoHD.jar\n')
            f.write('"%CURRENTDIR%\\jre\\bin\\java.exe" -classpath "%CLAZZPATH%" gui.Face1 -batch "%ctab%"\n')
            f.write('exit\n')
        
    except Exception as e:
        return {"status": "error creating run.bat", "message": str(e)}
        
    # Generate a system call to run ProvisoHD
    try:
        iret = subprocess.run(
            generated["run.bat"],
            capture_output=True,
            text=True,
            check=True,
            shell=True,
        )
    except Exception as e:
        return {"status": "error running ProvisoHD", "message": str(e)}
        
    # Return the contingency analysis results.
    VoltageViolations = pd.read_excel(
        generated["output.xlsx"], sheet_name="VoltageViolations"
    ).to_dict(orient='dict')
    PerUnitFlowViolations = pd.read_excel(
        generated["output.xlsx"], sheet_name="PerUnitFlowViolations"
    ).to_dict(orient='dict')
    UnsolvedContingencies = pd.read_excel(
        generated["output.xlsx"], sheet_name="UnsolvedDescriptor"
    ).to_dict(orient='dict')
    return {
        'status': 'success',
        'VoltageViolations': VoltageViolations,
        'PerUnitFlowViolations': PerUnitFlowViolations,
        'UnsolvedContingencies': UnsolvedContingencies
    }    
    

def _resolve_enum(enum_name: str, value: Union[str, int]) -> Any:
    """Resolve an enum member from PslfPython.common.enums by name or integer value."""
    from PslfPython.common import enums as en

    enum_cls = getattr(en, enum_name)
    if isinstance(value, int):
        return enum_cls(value)
    if isinstance(value, str):
        key = value.strip().upper()
        if hasattr(enum_cls, key):
            return getattr(enum_cls, key)
        if value.isdigit() or (value.startswith("-") and value[1:].isdigit()):
            return enum_cls(int(value))
    raise ValueError(f"Invalid {enum_name} value: {value!r}")


# ------------------------------------------------------------------
# Power Flow APIs
# ------------------------------------------------------------------


@mcp.tool()
def ac_flow(
    branch_from_bus: int,
    branch_to_bus: int,
    ck: str,
    return_type: Union[str, int] = "MW_LOSS",
) -> Dict[str, Any]:
    """
    Return the flow or loss at the from-bus end of a designated AC branch.

    Args:
        branch_from_bus: External bus number of the from bus.
        branch_to_bus: External bus number of the to bus.
        ck: Circuit identifier of the branch.
        return_type: FlowReturnType enum name or integer (default "MW_LOSS").

    Returns:
        Dict with status and flow_value.
    """
    try:
        _ensure_pslf()
        rt = _resolve_enum("FlowReturnType", return_type)
        val = PslfApis.ac_flow(branch_from_bus, branch_to_bus, ck, rt)
        return {"status": "success", "flow_value": val}
    except Exception as e:
        return {"status": "error calculating AC flow", "message": str(e)}


@mcp.tool()
def ac_number(identifier: str, flag: int = 0) -> Dict[str, Any]:
    """
    Return the bus index or external bus number of an AC bus given its identifier.

    Args:
        identifier: Bus external number as string or full name and base kV separated by space.
        flag: Return mode: 0 for bus index (default), 1 for external bus number.

    Returns:
        Dict with status and bus_number_or_index.
    """
    try:
        _ensure_pslf()
        val = PslfApis.ac_number(identifier, flag)
        return {"status": "success", "bus_number_or_index": val}
    except Exception as e:
        return {"status": "error looking up AC bus number", "message": str(e)}


@mcp.tool()
def ac_transfer(report: str, input_file: str) -> Dict[str, Any]:
    """
    Estimate network transfer limitations using complete AC solutions.

    Args:
        report: Name of file or printer to receive output report.
        input_file: Name of file specifying transaction and contingencies.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.ac_transfer(checked_path(report), checked_path(input_file))
        return {"status": "success" if iret == 0 else "error in ac_transfer", "result_code": iret}
    except Exception as e:
        return {"status": "error running ac_transfer", "message": str(e)}


@mcp.tool()
def add_injection_element(
    injection_group_name: str,
    element_object: str,
    preferred_calculation_option: int,
    preferred_element_value: float,
) -> Dict[str, Any]:
    """
    Add an element (bus, load, generator, or another injection group) to an injection group.

    Args:
        injection_group_name: Name of the target injection group.
        element_object: String representation of the element to add.
        preferred_calculation_option: Participation option integer.
        preferred_element_value: Participation value of the element.

    Returns:
        Dict with status and added boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.add_injection_element(
            injection_group_name,
            element_object,
            preferred_calculation_option,
            preferred_element_value,
        )
        return {"status": "success" if ok else "error adding injection element", "added": ok}
    except Exception as e:
        return {"status": "error adding injection element", "message": str(e)}


@mcp.tool()
def add_injection_group(injection_group_name: str) -> Dict[str, Any]:
    """
    Add a new injection group to the working case.

    Args:
        injection_group_name: Name of the injection group to add.

    Returns:
        Dict with status and added boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.add_injection_group(injection_group_name)
        return {"status": "success" if ok else "error adding injection group", "added": ok}
    except Exception as e:
        return {"status": "error adding injection group", "message": str(e)}


@mcp.tool()
def add_record(
    table_type: Union[str, int],
    element_id: str,
    str_list: str = "",
    param_list: str = "",
) -> Dict[str, Any]:
    """
    Insert a new element record after the last one in the corresponding table of the working case.

    Args:
        table_type: TableType enum name (e.g., "BUS", "SECDD", "TRANSFORMER") or integer.
        element_id: String identifier for the element (format depends on table_type).
        str_list: Space-separated list of member names to initialize (default "").
        param_list: Space-separated list of values corresponding to str_list (default "").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        tt = _resolve_enum("TableType", table_type)
        iret = PslfApis.add_record(tt, element_id, str_list, param_list)
        return {"status": "success" if iret == 0 else "error adding record", "result_code": iret}
    except Exception as e:
        return {"status": "error adding record", "message": str(e)}


@mcp.tool()
def adjacent_area_zone(
    flag: Union[str, int] = "AREA",
    number: int = 1,
) -> Dict[str, Any]:
    """
    Return the number of adjacent areas, zones, or balancing authorities connected to a given number.

    Args:
        flag: AdjancentGroupType enum name ("AREA", "ZONE", "BALANCING_AUTHORITY") or integer.
        number: Area, zone, or balancing authority number.

    Returns:
        Dict with status and adjacent_count.
    """
    try:
        _ensure_pslf()
        grp = _resolve_enum("AdjancentGroupType", flag)
        count = PslfApis.adjacent_area_zone(grp, number)
        return {"status": "success", "adjacent_count": count}
    except Exception as e:
        return {"status": "error finding adjacent area/zone", "message": str(e)}


@mcp.tool()
def adjacent_buses(
    bus_number: int,
    flag: int = 0,
    breaker_flag: int = 0,
) -> Dict[str, Any]:
    """
    Return the number of buses adjacent to the specified bus.

    Args:
        bus_number: External bus number.
        flag: 0 (default) or 1 to account for 3-winding transformer out-of-service windings.
        breaker_flag: 0 (default) to include switches/breakers, 1 to exclude them.

    Returns:
        Dict with status and adjacent_count.
    """
    try:
        _ensure_pslf()
        count = PslfApis.adjacent_buses(bus_number, flag, breaker_flag)
        return {"status": "success", "adjacent_count": count}
    except Exception as e:
        return {"status": "error finding adjacent buses", "message": str(e)}


@mcp.tool()
def adjacent_substations(number: int, outflag: int = 0) -> Dict[str, Any]:
    """
    Return the number of substations and unassigned buses adjacent to a given substation.

    Args:
        number: Substation external number.
        outflag: 0 (default) for external numbers, 1 for internal indices.

    Returns:
        Dict with status and adjacent_count.
    """
    try:
        _ensure_pslf()
        count = PslfApis.adjacent_substations(number, outflag)
        return {"status": "success", "adjacent_count": count}
    except Exception as e:
        return {"status": "error finding adjacent substations", "message": str(e)}


@mcp.tool()
def area_report(
    report_file: str = "",
    append: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    Display or write area generation, load, interchange, and loss totals.

    Args:
        report_file: Output file path; empty string prints to screen (default "").
        append: Whether to append to the report file (default False).
        selective_output: Whether to use selective output (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report_file) if report_file else ""
        iret = PslfApis.area_report(rf, append, selective_output)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error generating area report", "message": str(e)}


@mcp.tool()
def build_effective_branches(tp: Union[str, int] = "ALL") -> Dict[str, Any]:
    """
    Build the effective (internal) branch and transformer list.

    Args:
        tp: EffectiveBranchOption enum name ("ALL", "IN_SERVICE", "JUMPERS") or integer.

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        opt = _resolve_enum("EffectiveBranchOption", tp)
        PslfApis.build_effective_branches(opt)
        return {"status": "success"}
    except Exception as e:
        return {"status": "error building effective branches", "message": str(e)}


@mcp.tool()
def build_efield(
    append: bool,
    efield_type: Union[str, int],
    amplitude: float,
    angle: float,
    centlat: float,
    centlong: float,
    bandlat: float,
    bandlong: float,
) -> Dict[str, Any]:
    """
    Generate and write E-field data into the E-field table for non-uniform GMD studies.

    Args:
        append: True to append to existing E-field table, False to overwrite.
        efield_type: EfieldType enum name or integer.
        amplitude: Magnitude of the E-field.
        angle: Angle of the E-field in degrees.
        centlat: Central latitude of the rectangle.
        centlong: Central longitude of the rectangle.
        bandlat: Latitude band width in km.
        bandlong: Longitude band width.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        et = _resolve_enum("EfieldType", efield_type)
        iret = PslfApis.build_efield(
            append, et, amplitude, angle, centlat, centlong, bandlat, bandlong
        )
        return {"status": "success" if iret == 0 else "error building efield", "result_code": iret}
    except Exception as e:
        return {"status": "error building efield", "message": str(e)}


@mcp.tool()
def bus_internal_index(external_bus_number: int) -> Dict[str, Any]:
    """
    Look up the internal Bus table index for a given external bus number.

    Args:
        external_bus_number: External bus number.

    Returns:
        Dict with status and bus_index.
    """
    try:
        _ensure_pslf()
        idx = PslfApis.bus_internal_index(external_bus_number)
        return {"status": "success", "bus_index": idx}
    except Exception as e:
        return {"status": "error looking up bus internal index", "message": str(e)}


@mcp.tool()
def calculate_ac_flow(rating_number: int = 1) -> Dict[str, Any]:
    """
    Calculate AC flow on every branch in the system and place results in the Flox table.

    Args:
        rating_number: Rating number (1-8) used for per-unit loading (default 1).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.calculate_ac_flow(rating_number)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error calculating AC flows", "message": str(e)}


@mcp.tool()
def calculate_area_ties() -> Dict[str, Any]:
    """
    Calculate total MW and MVAR flows between pairs of areas.

    Returns:
        Dict with status and num_ties.
    """
    try:
        _ensure_pslf()
        num = PslfApis.calculate_area_ties()
        return {"status": "success", "num_ties": num}
    except Exception as e:
        return {"status": "error calculating area ties", "message": str(e)}


@mcp.tool()
def calculate_area_zone(flag: Union[str, int] = "AREA") -> Dict[str, Any]:
    """
    Execute area, zone, or owner total calculations for subsequent get_area_zone calls.

    Args:
        flag: AZTotalFlag enum name ("AREA", "ZONE", "OWNER") or integer (default "AREA").

    Returns:
        Dict with status and total_value.
    """
    try:
        _ensure_pslf()
        az = _resolve_enum("AZTotalFlag", flag)
        val = PslfApis.calculate_area_zone(az)
        return {"status": "success", "total_value": val}
    except Exception as e:
        return {"status": "error calculating area/zone totals", "message": str(e)}


@mcp.tool()
def calculate_dc_flow(rating_number: int = 1) -> Dict[str, Any]:
    """
    Calculate DC flow on every branch in the system and place results in the Flox table.

    Args:
        rating_number: Rating number (1-8) used for per-unit loading (default 1).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.calculate_dc_flow(rating_number)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error calculating DC flows", "message": str(e)}


@mcp.tool()
def calculate_distribution_factor(report: str, input_file: str) -> Dict[str, Any]:
    """
    Calculate branch outage distribution factors and scan designated areas for overloads.

    Args:
        report: Name of file or printer to receive output.
        input_file: Name of file specifying transaction and contingencies.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.calculate_distribution_factor(
            checked_path(report), checked_path(input_file)
        )
        return {"status": "success" if iret == 0 else "error calculating distribution factor", "result_code": iret}
    except Exception as e:
        return {"status": "error calculating distribution factor", "message": str(e)}


@mcp.tool()
def calculate_geomagnetically_induced_currents(
    solve_after_gic: bool = True,
) -> Dict[str, Any]:
    """
    Calculate geomagnetically induced currents (GICs) for the loaded case.

    Args:
        solve_after_gic: True to run a power flow solution after GIC calculation (default True).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.calculate_geomagnetically_induced_currents(solve_after_gic)
        return {"status": "success" if iret == 0 else "error calculating GICs", "result_code": iret}
    except Exception as e:
        return {"status": "error calculating GICs", "message": str(e)}


@mcp.tool()
def calculate_gic_rotating_efield_angle(
    event_type: Union[str, int],
    magnitude: float,
    anglestep: float = 30.0,
    amps: float = 75.0,
) -> Dict[str, Any]:
    """
    Rotate E-field orientation from 0 to 360 degrees and report worst transformer GICs.

    Args:
        event_type: GmdEventType enum name or integer.
        magnitude: Magnitude of the GMD event.
        anglestep: Angle rotation step size in degrees (default 30.0).
        amps: Current threshold in amps for reporting (default 75.0).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        et = _resolve_enum("GmdEventType", event_type)
        iret = PslfApis.calculate_gic_rotating_efield_angle(
            et, magnitude, anglestep, amps
        )
        return {"status": "success" if iret == 0 else "error calculating rotating GIC", "result_code": iret}
    except Exception as e:
        return {"status": "error calculating rotating GIC", "message": str(e)}


@mcp.tool()
def calculate_interface_flows() -> Dict[str, Any]:
    """
    Calculate flows on BranchInterface and Interface total flows.

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        PslfApis.calculate_interface_flows()
        return {"status": "success"}
    except Exception as e:
        return {"status": "error calculating interface flows", "message": str(e)}


@mcp.tool()
def calculate_zone_ties() -> Dict[str, Any]:
    """
    Calculate total MW and MVAR flows between pairs of zones.

    Returns:
        Dict with status and num_ties.
    """
    try:
        _ensure_pslf()
        num = PslfApis.calculate_zone_ties()
        return {"status": "success", "num_ties": num}
    except Exception as e:
        return {"status": "error calculating zone ties", "message": str(e)}


@mcp.tool()
def change_record(
    table_type: Union[str, int],
    element_identifier: str,
    str_list: str = "",
    param_list: str = "",
) -> Dict[str, Any]:
    """
    Modify the data of an existing element in the working case.

    Args:
        table_type: TableType enum name or integer.
        element_identifier: String identifier for the element to modify.
        str_list: Space-separated list of member names to modify (default "").
        param_list: Space-separated list of new values (default "").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        tt = _resolve_enum("TableType", table_type)
        iret = PslfApis.change_record(tt, element_identifier, str_list, param_list)
        return {"status": "success" if iret == 0 else "error changing record", "result_code": iret}
    except Exception as e:
        return {"status": "error changing record", "message": str(e)}


@mcp.tool()
def create_operations_dyd(
    output_dyd_file: str,
    operation_case_file: str,
    planning_case_file: str,
    planning_dyd_file: str,
    mapping_file: str,
    filter_list_file: str,
) -> Dict[str, Any]:
    """
    Create a dynamics data file (.dyd) for an operations case from planning case data.

    Args:
        output_dyd_file: Path to the output .dyd file to create.
        operation_case_file: Path to the operations .sav case file.
        planning_case_file: Path to the planning .sav case file.
        planning_dyd_file: Path to the planning .dyd file.
        mapping_file: Path to the generator mapping file.
        filter_list_file: Path to the dynamic model filter list file.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.create_operations_dyd(
            checked_path(output_dyd_file),
            checked_path(operation_case_file),
            checked_path(planning_case_file),
            checked_path(planning_dyd_file),
            checked_path(mapping_file),
            checked_path(filter_list_file),
        )
        return {"status": "success" if iret == 0 else "error creating operations dyd", "result_code": iret}
    except Exception as e:
        return {"status": "error creating operations dyd", "message": str(e)}


@mcp.tool()
def create_subsystem(
    subsystem_name: str,
    bus_list: List[int],
    create_power_flow_case: bool = False,
) -> Dict[str, Any]:
    """
    Carve out and create a subsystem from the currently loaded power flow base case.

    Args:
        subsystem_name: Name of the subsystem.
        bus_list: List of bus numbers that define the subsystem.
        create_power_flow_case: True to create and save a .sav file (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.create_subsystem(
            subsystem_name, bus_list, create_power_flow_case
        )
        return {"status": "success" if iret >= 0 else "error creating subsystem", "result_code": iret}
    except Exception as e:
        return {"status": "error creating subsystem", "message": str(e)}


@mcp.tool()
def dc_flow(
    branch_from_bus: int,
    branch_to_bus: int,
    ck: str,
    return_type: Union[str, int] = "MW_LOSS",
) -> Dict[str, Any]:
    """
    Return the flow or loss at the from-bus end of a designated branch using DC load flow.

    Args:
        branch_from_bus: External bus number of the from bus.
        branch_to_bus: External bus number of the to bus.
        ck: Circuit identifier of the branch.
        return_type: FlowReturnType enum name or integer (default "MW_LOSS").

    Returns:
        Dict with status and flow_value.
    """
    try:
        _ensure_pslf()
        rt = _resolve_enum("FlowReturnType", return_type)
        val = PslfApis.dc_flow(branch_from_bus, branch_to_bus, ck, rt)
        return {"status": "success", "flow_value": val}
    except Exception as e:
        return {"status": "error calculating DC flow", "message": str(e)}


@mcp.tool()
def dc_loadflow() -> Dict[str, Any]:
    """
    Solve the network using DC load flow assumptions (voltages and taps at 1.0 p.u.).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.dc_loadflow()
        return {"status": "success" if iret == 0 else "error in dc_loadflow", "result_code": iret}
    except Exception as e:
        return {"status": "error running dc_loadflow", "message": str(e)}


@mcp.tool()
def dc_number(identifier: str, flag: int = 0) -> Dict[str, Any]:
    """
    Return the bus index or external bus number of a DC bus given its identifier.

    Args:
        identifier: DC bus external number as string or name and base kV separated by space.
        flag: Return mode: 0 for bus index (default), 1 for external bus number.

    Returns:
        Dict with status and dcbus_number_or_index.
    """
    try:
        _ensure_pslf()
        val = PslfApis.dc_number(identifier, flag)
        return {"status": "success", "dcbus_number_or_index": val}
    except Exception as e:
        return {"status": "error looking up DC bus number", "message": str(e)}


@mcp.tool()
def dc_transfer(report: str, input_file: str) -> Dict[str, Any]:
    """
    Estimate network transfer limitations using DC analogy.

    Args:
        report: Name of file or printer to receive output report.
        input_file: Name of file specifying transaction and contingencies.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.dc_transfer(checked_path(report), checked_path(input_file))
        return {"status": "success" if iret == 0 else "error in dc_transfer", "result_code": iret}
    except Exception as e:
        return {"status": "error running dc_transfer", "message": str(e)}


@mcp.tool()
def dcbus_internal_index(bus_number: int) -> Dict[str, Any]:
    """
    Return the internal DC bus index for a given external DC bus number.

    Args:
        bus_number: External DC bus number.

    Returns:
        Dict with status and dcbus_index.
    """
    try:
        _ensure_pslf()
        idx = PslfApis.dcbus_internal_index(bus_number)
        return {"status": "success", "dcbus_index": idx}
    except Exception as e:
        return {"status": "error looking up DC bus internal index", "message": str(e)}


@mcp.tool()
def delete_by_level_from_case(level: int) -> Dict[str, Any]:
    """
    Delete records from data tables where the designated member value is <= level.

    Args:
        level: Level threshold for deleting records.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.delete_by_level_from_case(level)
        return {"status": "success" if iret == 0 else "error deleting by level", "result_code": iret}
    except Exception as e:
        return {"status": "error deleting by level", "message": str(e)}


@mcp.tool()
def delete_injection_element(
    injection_group_name: str,
    element_object: str,
    preferred_calculation_option: int,
    preferred_element_value: float,
) -> Dict[str, Any]:
    """
    Delete an element from an injection group.

    Args:
        injection_group_name: Name of the injection group.
        element_object: String representation of the element to delete.
        preferred_calculation_option: Participation option integer.
        preferred_element_value: Participation value of the element.

    Returns:
        Dict with status and deleted boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.delete_injection_element(
            injection_group_name,
            element_object,
            preferred_calculation_option,
            preferred_element_value,
        )
        return {"status": "success" if ok else "error deleting injection element", "deleted": ok}
    except Exception as e:
        return {"status": "error deleting injection element", "message": str(e)}


@mcp.tool()
def delete_injection_group(injection_group_name: str) -> Dict[str, Any]:
    """
    Delete an injection group from the working case.

    Args:
        injection_group_name: Name of the injection group to delete.

    Returns:
        Dict with status and deleted boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.delete_injection_group(injection_group_name)
        return {"status": "success" if ok else "error deleting injection group", "deleted": ok}
    except Exception as e:
        return {"status": "error deleting injection group", "message": str(e)}


@mcp.tool()
def delete_record(
    table_type: Union[str, int],
    element_identifier: str = "",
) -> Dict[str, Any]:
    """
    Delete an existing element record from the working case based on its identifier.

    Args:
        table_type: TableType enum name or integer.
        element_identifier: String identifier for the element to delete (default "").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        tt = _resolve_enum("TableType", table_type)
        iret = PslfApis.delete_record(tt, element_identifier)
        return {"status": "success" if iret == 0 else "error deleting record", "result_code": iret}
    except Exception as e:
        return {"status": "error deleting record", "message": str(e)}


@mcp.tool()
def econ_accumulate_area_group() -> Dict[str, Any]:
    """
    Accumulate area and group totals for economic dispatch.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.econ_accumulate_area_group()
        return {"status": "success" if iret == 0 else "error accumulating area/group", "result_code": iret}
    except Exception as e:
        return {"status": "error accumulating area/group", "message": str(e)}


@mcp.tool()
def econ_commitment1(out_file: str = "") -> Dict[str, Any]:
    """
    Execute unit commitment and economic dispatch (mode 1).

    Args:
        out_file: Name of file to receive error and progress messages (default "").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        of = checked_path(out_file) if out_file else ""
        iret = PslfApis.econ_commitment1(of)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error running econ_commitment1", "message": str(e)}


@mcp.tool()
def econ_commitment2(out_file: str = "") -> Dict[str, Any]:
    """
    Execute unit commitment and economic dispatch (mode 2).

    Args:
        out_file: Name of file to receive error and progress messages (default "").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        of = checked_path(out_file) if out_file else ""
        iret = PslfApis.econ_commitment2(of)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error running econ_commitment2", "message": str(e)}


@mcp.tool()
def econ_commitment3(out_file: str = "") -> Dict[str, Any]:
    """
    Execute unit commitment only (mode 3).

    Args:
        out_file: Name of file to receive error and progress messages (default "").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        of = checked_path(out_file) if out_file else ""
        iret = PslfApis.econ_commitment3(of)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error running econ_commitment3", "message": str(e)}


@mcp.tool()
def econ_dispatch(file: str) -> Dict[str, Any]:
    """
    Execute economic dispatch calculation directly, bypassing unit commitment.

    Args:
        file: Name of file to receive error and progress messages.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.econ_dispatch(checked_path(file))
        return {"status": "success" if iret == 0 else "error in econ_dispatch", "result_code": iret}
    except Exception as e:
        return {"status": "error running econ_dispatch", "message": str(e)}


@mcp.tool()
def econ_loss_factor() -> Dict[str, Any]:
    """
    Calculate group losses based on load flow data in the working case.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.econ_loss_factor()
        return {"status": "success" if iret == 0 else "error calculating econ_loss_factor", "result_code": iret}
    except Exception as e:
        return {"status": "error calculating econ_loss_factor", "message": str(e)}


@mcp.tool()
def econ_read_ge(file: str) -> Dict[str, Any]:
    """
    Read economic dispatch data from a GE (.ede) file.

    Args:
        file: Path to the .ede economic dispatch data file.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.econ_read_ge(checked_path(file))
        return {"status": "success" if iret == 0 else "error reading GE econ file", "result_code": iret}
    except Exception as e:
        return {"status": "error reading GE econ file", "message": str(e)}


@mcp.tool()
def econ_read_psap(file: str) -> Dict[str, Any]:
    """
    Read economic dispatch data from a Philadelphia Electric (.edp) file.

    Args:
        file: Path to the .edp economic dispatch data file.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.econ_read_psap(checked_path(file))
        return {"status": "success" if iret == 0 else "error reading PSAP econ file", "result_code": iret}
    except Exception as e:
        return {"status": "error reading PSAP econ file", "message": str(e)}


@mcp.tool()
def econ_read_pti(file: str) -> Dict[str, Any]:
    """
    Read economic dispatch data from a PTI PSS/E (.edi) file.

    Args:
        file: Path to the .edi economic dispatch data file.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.econ_read_pti(checked_path(file))
        return {"status": "success" if iret == 0 else "error reading PTI econ file", "result_code": iret}
    except Exception as e:
        return {"status": "error reading PTI econ file", "message": str(e)}


@mcp.tool()
def econ_write_ge(file: str = "econ_write_ge.ede") -> Dict[str, Any]:
    """
    Write economic dispatch data to a GE (.ede) file.

    Args:
        file: Path to the output .ede file (default "econ_write_ge.ede").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.econ_write_ge(checked_path(file))
        return {"status": "success" if iret == 0 else "error writing GE econ file", "result_code": iret}
    except Exception as e:
        return {"status": "error writing GE econ file", "message": str(e)}


@mcp.tool()
def equivalent_network(
    report_file: str,
    max_equivalent_branch: float,
    min_equivalent_generator: float,
    min_equivalent_shunt: float,
    bound: int,
) -> Dict[str, Any]:
    """
    Replace part of the working system with its electrical network equivalent.

    Args:
        report_file: Name of the report file to receive output.
        max_equivalent_branch: Maximum equivalent branch impedance Z (p.u.).
        min_equivalent_generator: Minimum equivalent generator MVA.
        min_equivalent_shunt: Minimum equivalent shunt admittance Y (p.u.).
        bound: Boundary current code (0, 1, 2, or 3).

    Returns:
        Dict with status and succeeded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.equivalent_network(
            checked_path(report_file),
            max_equivalent_branch,
            min_equivalent_generator,
            min_equivalent_shunt,
            bound,
        )
        return {"status": "success" if ok else "error creating equivalent network", "succeeded": ok}
    except Exception as e:
        return {"status": "error creating equivalent network", "message": str(e)}


@mcp.tool()
def estimate_gmd(fix_data_flag: bool = True) -> Dict[str, Any]:
    """
    Estimate GMD data based on the power flow case loaded in memory.

    Args:
        fix_data_flag: True to fix estimated GMD data (default True).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.estimate_gmd(fix_data_flag)
        return {"status": "success" if iret == 0 else "error estimating GMD", "result_code": iret}
    except Exception as e:
        return {"status": "error estimating GMD", "message": str(e)}


@mcp.tool()
def export_cgmes_zip(output_zip: str) -> Dict[str, Any]:
    """
    Export the live PSLF case to a CGMES zip file.

    Args:
        output_zip: Full path for the output CGMES zip file.

    Returns:
        Dict with status and exported boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.export_cgmes_zip(checked_path(output_zip))
        return {"status": "success" if ok else "error exporting CGMES zip", "exported": ok}
    except Exception as e:
        return {"status": "error exporting CGMES zip", "message": str(e)}


@mcp.tool()
def export_epc(
    file_name: str,
    print_headers: bool = False,
    selective_output: bool = False,
    export_tielines: bool = True,
    export_by_service_date: bool = False,
    table_flag: bool = False,
    table_list: str = "1111111111111111111111111111111",
    version: int = 24,
    azflag: int = 1,
) -> Dict[str, Any]:
    """
    Export load flow data in EPC format.

    Args:
        file_name: Name of the EPC file to write.
        print_headers: Format page or record with a header (default False).
        selective_output: Select output by area/zone/bus/kV/BA tables (default False).
        export_tielines: Export tie lines (default True).
        export_by_service_date: Export by in-service and retirement dates (default False).
        table_flag: Consider table_list flags (default False).
        table_list: 31-character string of 0/1 flags for tables to export.
        version: Major PSLF version number for export (default 24).
        azflag: Area/zone export mode (0, 1, or 2; default 1).

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        PslfApis.export_epc(
            checked_path(file_name),
            print_headers,
            selective_output,
            export_tielines,
            export_by_service_date,
            table_flag,
            table_list,
            version,
            azflag,
        )
        return {"status": "success"}
    except Exception as e:
        return {"status": "error exporting EPC", "message": str(e)}


@mcp.tool()
def export_extended_records(file_name: str) -> Dict[str, Any]:
    """
    Write an extended record data text file.

    Args:
        file_name: Name of file to write output to.

    Returns:
        Dict with status and exported boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.export_extended_records(checked_path(file_name))
        return {"status": "success" if ok else "error exporting extended records", "exported": ok}
    except Exception as e:
        return {"status": "error exporting extended records", "message": str(e)}


@mcp.tool()
def find_display_islands(file: str = "islands.txt") -> Dict[str, Any]:
    """
    Find and display electrical islands in the power system.

    Args:
        file: Output report file name; empty string prints to screen (default "islands.txt").

    Returns:
        Dict with status and num_islands.
    """
    try:
        _ensure_pslf()
        rf = checked_path(file) if file else ""
        num = PslfApis.find_display_islands(rf)
        return {"status": "success", "num_islands": num}
    except Exception as e:
        return {"status": "error finding islands", "message": str(e)}


@mcp.tool()
def flow_index(from_bus: int, to_bus: int, ck: str) -> Dict[str, Any]:
    """
    Return the index in the Flox table for the record describing flow in a branch.

    Args:
        from_bus: External number of the from bus.
        to_bus: External number of the to bus.
        ck: Circuit identifier of the transmission line or transformer.

    Returns:
        Dict with status and flox_index.
    """
    try:
        _ensure_pslf()
        idx = PslfApis.flow_index(from_bus, to_bus, ck)
        return {"status": "success", "flox_index": idx}
    except Exception as e:
        return {"status": "error looking up flow index", "message": str(e)}


@mcp.tool()
def get_area_ties(
    num_ties: int,
    from_number: int,
    to_number: int,
    return_flag: Union[str, int] = "TIE_LINE_MW",
) -> Dict[str, Any]:
    """
    Return area-to-area tie-line results for a specified area pair.

    Args:
        num_ties: Total number of area-to-area tie lines returned by calculate_area_ties().
        from_number: From area number.
        to_number: To area number.
        return_flag: TiesValueType enum name ("TIE_LINE_MW", "TIE_LINE_MVAR", "NUMBER_OF_TIE_LINES") or int.

    Returns:
        Dict with status and value.
    """
    try:
        _ensure_pslf()
        rf = _resolve_enum("TiesValueType", return_flag)
        val = PslfApis.get_area_ties(num_ties, from_number, to_number, rf)
        return {"status": "success", "value": val}
    except Exception as e:
        return {"status": "error getting area ties", "message": str(e)}


@mcp.tool()
def get_area_zone(
    flag: Union[str, int],
    number: int,
    option: int = 1,
) -> Dict[str, Any]:
    """
    Return area, zone, or owner totals computed by calculate_area_zone().

    Args:
        flag: AZTotalFlag enum name ("AREA", "ZONE", "OWNER") or integer.
        number: Area, zone, or owner number.
        option: Quantity selector integer (1-35; default 1 for loss MW).

    Returns:
        Dict with status and value.
    """
    try:
        _ensure_pslf()
        az = _resolve_enum("AZTotalFlag", flag)
        val = PslfApis.get_area_zone(az, number, option)
        return {"status": "success", "value": val}
    except Exception as e:
        return {"status": "error getting area/zone total", "message": str(e)}


@mcp.tool()
def get_model_parameters(
    from_bus: int,
    to_bus: int,
    identifier: str,
    sec: int,
    model_name: str,
    param_name: str,
) -> Dict[str, Any]:
    """
    Return the value of a parameter for a specified dynamic simulation model.

    Args:
        from_bus: External bus number at which the component is connected.
        to_bus: External to-bus number, or -1 if not needed.
        identifier: Two-character circuit or component identifier.
        sec: Section number.
        model_name: Name of the dynamic model.
        param_name: Name of the parameter to retrieve (lowercase).

    Returns:
        Dict with status and value.
    """
    try:
        _ensure_pslf()
        val = PslfApis.get_model_parameters(
            from_bus, to_bus, identifier, sec, model_name, param_name
        )
        return {"status": "success", "value": val}
    except Exception as e:
        return {"status": "error getting model parameter", "message": str(e)}


@mcp.tool()
def get_selective_edit() -> Dict[str, Any]:
    """
    Get the selective edit flag.

    Returns:
        Dict with status and selective_edit_flag.
    """
    try:
        _ensure_pslf()
        val = PslfApis.get_selective_edit()
        return {"status": "success", "selective_edit_flag": val}
    except Exception as e:
        return {"status": "error getting selective edit flag", "message": str(e)}


@mcp.tool()
def get_substation_bus_list(substation_number: int) -> Dict[str, Any]:
    """
    Return the total number of buses in a specified substation (bus list is stored in Ret).

    Args:
        substation_number: External substation number.

    Returns:
        Dict with status and num_buses.
    """
    try:
        _ensure_pslf()
        num = PslfApis.get_substation_bus_list(substation_number)
        return {"status": "success", "num_buses": num}
    except Exception as e:
        return {"status": "error getting substation bus list", "message": str(e)}


@mcp.tool()
def get_working_directory() -> Dict[str, Any]:
    """
    Get the current PSLF working directory.

    Returns:
        Dict with status and working_directory.
    """
    try:
        _ensure_pslf()
        wd = PslfApis.get_working_directory()
        return {"status": "success", "working_directory": wd}
    except Exception as e:
        return {"status": "error getting working directory", "message": str(e)}


@mcp.tool()
def get_zone_ties(
    num_ties: int,
    from_number: int,
    to_number: int,
    return_flag: Union[str, int] = "TIE_LINE_MW",
) -> Dict[str, Any]:
    """
    Return zone-to-zone tie-line results for a specified zone pair.

    Args:
        num_ties: Total number of zone-to-zone tie lines returned by calculate_zone_ties().
        from_number: From zone number.
        to_number: To zone number.
        return_flag: TiesValueType enum name ("TIE_LINE_MW", "TIE_LINE_MVAR", "NUMBER_OF_TIE_LINES") or int.

    Returns:
        Dict with status and value.
    """
    try:
        _ensure_pslf()
        rf = _resolve_enum("TiesValueType", return_flag)
        val = PslfApis.get_zone_ties(num_ties, from_number, to_number, rf)
        return {"status": "success", "value": val}
    except Exception as e:
        return {"status": "error getting zone ties", "message": str(e)}


@mcp.tool()
def import_cgmes(
    cgmes_files: List[str],
    include_dynamics: bool = False,
) -> Dict[str, Any]:
    """
    Import CGMES data (a zip file or multiple XML profile files) into the live PSLF case.

    Args:
        cgmes_files: List containing one ZIP path or multiple XML profile paths.
        include_dynamics: True to also import dynamics data (default False).

    Returns:
        Dict with status and imported boolean.
    """
    try:
        _ensure_pslf()
        paths = [checked_path(p) for p in cgmes_files]
        ok = PslfApis.import_cgmes(*paths, include_dynamics=include_dynamics)
        return {"status": "success" if ok else "error importing CGMES", "imported": ok}
    except Exception as e:
        return {"status": "error importing CGMES", "message": str(e)}


@mcp.tool()
def import_cmf(cfm_file: str, new_case: bool = True) -> Dict[str, Any]:
    """
    Read an IEEE common format (1965) load flow data file.

    Args:
        cfm_file: Path to the CMF file to read.
        new_case: True to create a new case (default True).

    Returns:
        Dict with status and imported boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.import_cmf(checked_path(cfm_file), new_case)
        return {"status": "success" if ok else "error importing CMF", "imported": ok}
    except Exception as e:
        return {"status": "error importing CMF", "message": str(e)}


@mcp.tool()
def import_epc(file: str, new_case: bool = True) -> Dict[str, Any]:
    """
    Read load flow data from an EPC file into the working case.

    Args:
        file: Path to the EPC file to import.
        new_case: True to import as a new case, False to append (default True).

    Returns:
        Dict with status and imported boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.import_epc(checked_path(file), new_case)
        return {"status": "success" if ok else "error importing EPC", "imported": ok}
    except Exception as e:
        return {"status": "error importing EPC", "message": str(e)}


@mcp.tool()
def import_extended_records(file_name: str, new_case: bool = True) -> Dict[str, Any]:
    """
    Read an extended record data text file.

    Args:
        file_name: Path to the extended record file to read.
        new_case: True to create a new case (default True).

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        PslfApis.import_extended_records(checked_path(file_name), new_case)
        return {"status": "success"}
    except Exception as e:
        return {"status": "error importing extended records", "message": str(e)}


@mcp.tool()
def import_wscc(wscc_file: str, new_case: bool = True) -> Dict[str, Any]:
    """
    Read a WSCC format load flow data file.

    Args:
        wscc_file: Path to the WSCC file to read.
        new_case: True to create a new case (default True).

    Returns:
        Dict with status and imported boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.import_wscc(checked_path(wscc_file), new_case)
        return {"status": "success" if ok else "error importing WSCC", "imported": ok}
    except Exception as e:
        return {"status": "error importing WSCC", "message": str(e)}


@mcp.tool()
def isolate(selected_buses: str, report_file: str = "") -> Dict[str, Any]:
    """
    Isolate a bus or range of buses.

    Args:
        selected_buses: Selected buses or range of buses (e.g., "1-5 10").
        report_file: Output report file path; empty string prints to screen (default "").

    Returns:
        Dict with status and isolated boolean.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report_file) if report_file else ""
        ok = PslfApis.isolate(selected_buses, rf)
        return {"status": "success" if ok else "error isolating buses", "isolated": ok}
    except Exception as e:
        return {"status": "error isolating buses", "message": str(e)}


@mcp.tool()
def isolate_no_swing_islands() -> Dict[str, Any]:
    """
    Search the system and isolate all buses in islands that have no swing bus.

    Returns:
        Dict with status and buses_isolated count.
    """
    try:
        _ensure_pslf()
        count = PslfApis.isolate_no_swing_islands()
        return {"status": "success", "buses_isolated": count}
    except Exception as e:
        return {"status": "error isolating no-swing islands", "message": str(e)}


@mcp.tool()
def load_case(file: str) -> Dict[str, Any]:
    """
    Load a powerflow .sav case file into PSLF.

    Args:
        file: Path to the .sav file to load.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.load_case(checked_path(file))
        return {"status": "success" if iret == 0 else "error loading case", "result_code": iret}
    except Exception as e:
        return {"status": "error loading case", "message": str(e)}


@mcp.tool()
def load_flow_output(
    report_file: str = "load_flow_output.txt",
    sort: str = "10000ffff",
) -> Dict[str, Any]:
    """
    Generate the main PSLF tabular load flow output report.

    Args:
        report_file: Name of output report file (default "load_flow_output.txt").
        sort: Sort code string (default "10000ffff").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.load_flow_output(checked_path(report_file), sort)
        return {"status": "success" if iret == 0 else "error generating load flow output", "result_code": iret}
    except Exception as e:
        return {"status": "error generating load flow output", "message": str(e)}


@mcp.tool()
def load_flow_output_extended(
    report_file: str = "load_flow_output_extended.txt",
    sort: str = "10000ffff",
) -> Dict[str, Any]:
    """
    Generate extended tabular load flow output (outx format).

    Args:
        report_file: Name of output report file (default "load_flow_output_extended.txt").
        sort: Sort code string (default "10000ffff").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.load_flow_output_extended(checked_path(report_file), sort)
        return {"status": "success" if iret == 0 else "error generating extended load flow output", "result_code": iret}
    except Exception as e:
        return {"status": "error generating extended load flow output", "message": str(e)}


@mcp.tool()
def load_trip(bus_number: Union[int, str], load_id: str) -> Dict[str, Any]:
    """
    Trip the load specified by bus_number and load_id.

    Args:
        bus_number: Bus number where the load is connected.
        load_id: Two-character ID of the load.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.load_trip(bus_number, load_id)
        return {"status": "success" if iret in (1, 2, 3, 4) else "error tripping load", "result_code": iret}
    except Exception as e:
        return {"status": "error tripping load", "message": str(e)}


@mcp.tool()
def long_id_index(
    table_type: Union[str, int],
    long_id: str,
    is_case_sensitive: bool = False,
) -> Dict[str, Any]:
    """
    Return the index of the record that describes a component specified by its long ID or name.

    Args:
        table_type: TableType enum name or integer.
        long_id: Long ID or name of the component.
        is_case_sensitive: True for case-sensitive matching (default False).

    Returns:
        Dict with status and record_index.
    """
    try:
        _ensure_pslf()
        tt = _resolve_enum("TableType", table_type)
        idx = PslfApis.long_id_index(tt, long_id, is_case_sensitive)
        return {"status": "success", "record_index": idx}
    except Exception as e:
        return {"status": "error looking up long_id_index", "message": str(e)}


@mcp.tool()
def loss_report(
    report: str = "loss_report.rep",
    append: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    Generate summary of totals of generation, load, and losses.

    Args:
        report: Output file path; empty string prints to screen (default "loss_report.rep").
        append: Whether to append to the report file (default False).
        selective_output: Whether to use selective output (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report) if report else ""
        iret = PslfApis.loss_report(rf, append, selective_output)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error generating loss report", "message": str(e)}


@mcp.tool()
def map_paths_from_operations_to_planning(
    operations_case: str,
    planning_case: str,
) -> Dict[str, Any]:
    """
    Map paths and interfaces between an operations case and a planning case based on topology.

    Args:
        operations_case: Path to the operations power flow case (.sav).
        planning_case: Path to the planning power flow case (.sav) with substation data populated.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.map_paths_from_operations_to_planning(
            checked_path(operations_case), checked_path(planning_case)
        )
        return {"status": "success" if iret >= 0 else "error mapping paths", "result_code": iret}
    except Exception as e:
        return {"status": "error mapping paths", "message": str(e)}


@mcp.tool()
def merge_history_file_case(
    history_file: str,
    unique_area_number: int,
) -> Dict[str, Any]:
    """
    Merge part of a case in a history file into the working case.

    Args:
        history_file: Name of the history file.
        unique_area_number: Unique area number to store temporary results.

    Returns:
        Dict with status and merged boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.merge_history_file_case(
            checked_path(history_file), unique_area_number
        )
        return {"status": "success" if ok else "error merging history file", "merged": ok}
    except Exception as e:
        return {"status": "error merging history file", "message": str(e)}


@mcp.tool()
def model_index(
    model_name: str,
    from_bus: int,
    to_bus: int,
    identifier: str,
    sec: int,
    status: int = -1,
) -> Dict[str, Any]:
    """
    Return the index of the record that describes a designated dynamic simulation model.

    Args:
        model_name: Name of the dynamic model.
        from_bus: External bus number at which the component is connected.
        to_bus: External to-bus number, or -1 if not needed.
        identifier: Two-character circuit or component identifier.
        sec: Section number, or 0 if not needed.
        status: Activation status to apply (-1 unchanged, 0 deactivate, 1 activate; default -1).

    Returns:
        Dict with status and model_index.
    """
    try:
        _ensure_pslf()
        idx = PslfApis.model_index(
            model_name, from_bus, to_bus, identifier, sec, status
        )
        return {"status": "success", "model_index": idx}
    except Exception as e:
        return {"status": "error looking up model index", "message": str(e)}


@mcp.tool()
def name_index(
    table_type: Union[str, int],
    name: str,
    case_flag: int = 0,
) -> Dict[str, Any]:
    """
    Return the index of the record describing a component in a name-addressable table.

    Args:
        table_type: TableType enum name or integer.
        name: Name of the element in the table.
        case_flag: 0 for case-sensitive (default), 1 for case-insensitive.

    Returns:
        Dict with status and record_index.
    """
    try:
        _ensure_pslf()
        tt = _resolve_enum("TableType", table_type)
        idx = PslfApis.name_index(tt, name, case_flag)
        return {"status": "success", "record_index": idx}
    except Exception as e:
        return {"status": "error looking up name_index", "message": str(e)}


@mcp.tool()
def next_flow(from_bus: int, to_bus: int, index: int = -1) -> Dict[str, Any]:
    """
    Return the next index in the Flox table for a designated transmission line or transformer.

    Args:
        from_bus: Branch from-bus external number.
        to_bus: Branch to-bus external number.
        index: Starting index (-1 to start at first record; default -1).

    Returns:
        Dict with status and flox_index.
    """
    try:
        _ensure_pslf()
        idx = PslfApis.next_flow(from_bus, to_bus, index)
        return {"status": "success", "flox_index": idx}
    except Exception as e:
        return {"status": "error looking up next_flow", "message": str(e)}


@mcp.tool()
def next_index(
    table_type: Union[str, int],
    from_bus: int,
    ck: str,
    index: int = -1,
) -> Dict[str, Any]:
    """
    Return the next record index for a designated power-system component.

    Args:
        table_type: TableType enum name or integer.
        from_bus: External bus number at which the component is connected.
        ck: Two-character circuit/component identifier (supports '*' or '**' wildcard).
        index: Starting index (-1 to start at first record; default -1).

    Returns:
        Dict with status and record_index.
    """
    try:
        _ensure_pslf()
        tt = _resolve_enum("TableType", table_type)
        idx = PslfApis.next_index(tt, from_bus, ck, index)
        return {"status": "success", "record_index": idx}
    except Exception as e:
        return {"status": "error looking up next_index", "message": str(e)}


@mcp.tool()
def open_edit_log(file_name: str, append: bool = False) -> Dict[str, Any]:
    """
    Enable or configure the editor's log file for tracking all changes made to case data.

    Args:
        file_name: Path or name of the edit log file.
        append: False to disable log, True to open and write changes (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.open_edit_log(checked_path(file_name), append)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error opening edit log", "message": str(e)}


@mcp.tool()
def optimal_order() -> Dict[str, Any]:
    """
    Build the optimal ordering table for use in system solutions.

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        PslfApis.optimal_order()
        return {"status": "success"}
    except Exception as e:
        return {"status": "error building optimal order", "message": str(e)}


@mcp.tool()
def print_to_pslf(message: str) -> Dict[str, Any]:
    """
    Print a message to the PSLF screen.

    Args:
        message: Message string to print.

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        PslfApis.print_to_pslf(message)
        return {"status": "success"}
    except Exception as e:
        return {"status": "error printing to PSLF", "message": str(e)}


@mcp.tool()
def pslf_version_info() -> Dict[str, Any]:
    """
    Get the PSLF major and minor version number.

    Returns:
        Dict with status and version.
    """
    try:
        _ensure_pslf()
        ver = PslfApis.pslf_version_info()
        return {"status": "success", "version": ver}
    except Exception as e:
        return {"status": "error getting PSLF version", "message": str(e)}


@mcp.tool()
def rate_report(
    report: str = "",
    append: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    List lines or transformers which exceed user-specified rating limits.

    Args:
        report: Output file path; empty string prints to screen (default "").
        append: Whether to append to the report file (default False).
        selective_output: Whether to use selective output (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report) if report else ""
        iret = PslfApis.rate_report(rf, append, selective_output)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error generating rate report", "message": str(e)}


@mcp.tool()
def read_gmd_file(
    file: str,
    fix_data_flag: bool = True,
    append: bool = False,
) -> Dict[str, Any]:
    """
    Load a GMD data file (.gmd) into memory.

    Args:
        file: Path to the GMD data file to load.
        fix_data_flag: True to verify/fix GMD data (default True).
        append: True to append to existing GMD data in memory (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.read_gmd_file(checked_path(file), fix_data_flag, append)
        return {"status": "success" if iret == 0 else "error reading GMD file", "result_code": iret}
    except Exception as e:
        return {"status": "error reading GMD file", "message": str(e)}


@mcp.tool()
def read_ras_file(file: str, append: bool = False) -> Dict[str, Any]:
    """
    Read a RAS file (.wcrf).

    Args:
        file: Path or name of the .wcrf file.
        append: True to append data (default False).

    Returns:
        Dict with status and loaded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.read_ras_file(checked_path(file), append)
        return {"status": "success" if ok else "error reading RAS file", "loaded": ok}
    except Exception as e:
        return {"status": "error reading RAS file", "message": str(e)}


@mcp.tool()
def read_raw_file(raw_file: str, multi_flag: bool = False) -> Dict[str, Any]:
    """
    Read a PSS/E RAW file (version 33 and above) into the working case.

    Args:
        raw_file: Path to the RAW file to read.
        multi_flag: True to represent multi-section lines using PSLF multi-section model (default False).

    Returns:
        Dict with status and loaded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.read_raw_file(checked_path(raw_file), multi_flag)
        return {"status": "success" if ok else "error reading RAW file", "loaded": ok}
    except Exception as e:
        return {"status": "error reading RAW file", "message": str(e)}


@mcp.tool()
def read_voltage_dependent_capacibility_curve(
    file: str,
    append: int = 0,
) -> Dict[str, Any]:
    """
    Read voltage dependent reactive capability curves and generator associations.

    Args:
        file: Filename of the voltage dependent reactive capability curve data file.
        append: 0 to start new setup (default), 1 to append to existing setup.

    Returns:
        Dict with status and loaded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.read_voltage_dependent_capacibility_curve(
            checked_path(file), append
        )
        return {"status": "success" if ok else "error reading capability curve", "loaded": ok}
    except Exception as e:
        return {"status": "error reading capability curve", "message": str(e)}


@mcp.tool()
def read_wsm_mapping(
    flag: Union[str, int],
    mapping_file: str,
) -> Dict[str, Any]:
    """
    Read generator mapping data from a WSM mapping file into planning or operations case.

    Args:
        flag: ReadWsmMappingOption enum name ("READ_INTO_PLANNING_CASE", "READ_INTO_OPERATIONS_CASE") or int.
        mapping_file: Path to the WSM mapping file.

    Returns:
        Dict with status and loaded boolean.
    """
    try:
        _ensure_pslf()
        opt = _resolve_enum("ReadWsmMappingOption", flag)
        ok = PslfApis.read_wsm_mapping(opt, checked_path(mapping_file))
        return {"status": "success" if ok else "error reading WSM mapping", "loaded": ok}
    except Exception as e:
        return {"status": "error reading WSM mapping", "message": str(e)}


@mcp.tool()
def record_index(
    table_type: Union[str, int],
    from_bus: int,
    to_bus: int,
    ck: str,
    sec: int = -1,
    status: int = -1,
    tertiary: int = -1,
) -> Dict[str, Any]:
    """
    Return the index of the record that describes a designated power-system component.

    Args:
        table_type: TableType enum name or integer.
        from_bus: External bus number at which component is connected (or from-bus).
        to_bus: External to-bus number, or -1 if not needed.
        ck: Two-character circuit or component identifier (use "**" for first match).
        sec: Section number for transmission lines (default -1).
        status: Status behavior (-1 unchanged, 0 open, 1 close, 2 bypass, 3 toggle; default -1).
        tertiary: Tertiary bus of a 3-winding transformer, or -1 (default -1).

    Returns:
        Dict with status and record_index.
    """
    try:
        _ensure_pslf()
        tt = _resolve_enum("TableType", table_type)
        idx = PslfApis.record_index(tt, from_bus, to_bus, ck, sec, status, tertiary)
        return {"status": "success", "record_index": idx}
    except Exception as e:
        return {"status": "error looking up record_index", "message": str(e)}


@mcp.tool()
def renumber_record(
    rec_type: Union[str, int],
    element_identifier: str,
    new_number: int,
) -> Dict[str, Any]:
    """
    Renumber or reroute a record (bus, branch, transformer, generator, load, shunt, SVD) to a new bus number.

    Args:
        rec_type: TableType enum name or integer.
        element_identifier: Record identifier string.
        new_number: New bus number to assign or move to.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        tt = _resolve_enum("TableType", rec_type)
        iret = PslfApis.renumber_record(tt, element_identifier, new_number)
        return {"status": "success" if iret == 0 else "error renumbering record", "result_code": iret}
    except Exception as e:
        return {"status": "error renumbering record", "message": str(e)}


@mcp.tool()
def reset_selective_edit() -> Dict[str, Any]:
    """
    Reset the selective edit flag.

    Returns:
        Dict with status and result.
    """
    try:
        _ensure_pslf()
        res = PslfApis.reset_selective_edit()
        return {"status": "success", "result": res}
    except Exception as e:
        return {"status": "error resetting selective edit", "message": str(e)}


@mcp.tool()
def run_epcl(epcl_file: str) -> Dict[str, Any]:
    """
    Run an EPCL program file.

    Args:
        epcl_file: Path to the EPCL (.p) file to run.

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        PslfApis.run_epcl(checked_path(epcl_file))
        return {"status": "success"}
    except Exception as e:
        return {"status": "error running EPCL", "message": str(e)}


@mcp.tool()
def save_case_as(file_name: str) -> Dict[str, Any]:
    """
    Save the current powerflow case to a specified .sav file.

    Args:
        file_name: Destination .sav file path.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.save_case(checked_path(file_name))
        return {"status": "success" if iret == 0 else "error saving case", "result_code": iret}
    except Exception as e:
        return {"status": "error saving case", "message": str(e)}


@mcp.tool()
def save_case_post_dyn_run(
    flag: Union[str, int] = "KEEP_GENERATOR_VAR_LIMITS",
) -> Dict[str, Any]:
    """
    Modify load flow data for post-transient conditions so it can be saved for conventional power flow.

    Args:
        flag: SavePostDynOption enum name ("KEEP_GENERATOR_VAR_LIMITS", "OPEN_UP_GENERATOR_VAR_LIMITS") or int.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        opt = _resolve_enum("SavePostDynOption", flag)
        iret = PslfApis.save_case_post_dyn_run(opt)
        return {"status": "success" if iret == 0 else "error saving post-dyn case", "result_code": iret}
    except Exception as e:
        return {"status": "error saving post-dyn case", "message": str(e)}


@mcp.tool()
def save_ras_file(file: str, selective_output: bool = False) -> Dict[str, Any]:
    """
    Save a RAS file (.wcrf).

    Args:
        file: Path of the .wcrf file to save.
        selective_output: True to filter data using selective flag (default False).

    Returns:
        Dict with status and saved boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.save_ras_file(checked_path(file), selective_output)
        return {"status": "success" if ok else "error saving RAS file", "saved": ok}
    except Exception as e:
        return {"status": "error saving RAS file", "message": str(e)}


@mcp.tool()
def scale_load_generation(
    output_file: str = "",
    from_number: int = 0,
    to_number: int = 0,
    flag: Union[str, int] = "AREA",
    mw_load_value_flag: str = "",
    mvar_load_value_flag: str = "",
    mw_gen_value_flag: str = "",
    mvar_gen_value_flag: str = "",
    mw_distributed_gen_value_flag: str = "",
    mvar_distributed_gen_value_flag: str = "",
    ignore_negative_loads: bool = False,
    ignore_negative_generators: bool = False,
    base_load_generators: bool = False,
    enforce_generator_limits: bool = False,
    generator_scaling_method: int = 0,
) -> Dict[str, Any]:
    """
    Scale load and generation in one or more areas, zones, buses, owners, or balancing authorities.

    Args:
        output_file: Output file path; empty prints to status window (default "").
        from_number: Start area/zone/bus/owner/BA number (default 0).
        to_number: End area/zone/bus/owner/BA number (default 0).
        flag: ScalFlags enum name ("AREA", "ZONE", "BUS", "OWNER", "BA") or integer.
        mw_load_value_flag: MW load scaling value+flag (e.g., "1.1r", "100v", "10i").
        mvar_load_value_flag: MVAR load scaling value+flag (e.g., "0.5r", "1.0s").
        mw_gen_value_flag: MW generation scaling value+flag.
        mvar_gen_value_flag: MVAR generation scaling value+flag.
        mw_distributed_gen_value_flag: MW distributed generation scaling value+flag.
        mvar_distributed_gen_value_flag: MVAR distributed generation scaling value+flag.
        ignore_negative_loads: Do not scale net-negative loads (default False).
        ignore_negative_generators: Do not scale generators with negative dispatch (default False).
        base_load_generators: Respect baseload generator behavior (default False).
        enforce_generator_limits: Enforce pmin/pmax during scaling (default False).
        generator_scaling_method: 0=uniform, 1=MW margin, 2=MVA base, 3=Pgen (default 0).

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        sf = _resolve_enum("ScalFlags", flag)
        of = checked_path(output_file) if output_file else ""
        PslfApis.scale_load_generation(
            output_file=of,
            from_number=from_number,
            to_number=to_number,
            flag=sf,
            mw_load_value_flag=mw_load_value_flag,
            mvar_load_value_flag=mvar_load_value_flag,
            mw_gen_value_flag=mw_gen_value_flag,
            mvar_gen_value_flag=mvar_gen_value_flag,
            mw_distributed_gen_value_flag=mw_distributed_gen_value_flag,
            mvar_distributed_gen_value_flag=mvar_distributed_gen_value_flag,
            ignore_negative_loads=ignore_negative_loads,
            ignore_negative_generators=ignore_negative_generators,
            base_load_generators=base_load_generators,
            enforce_generator_limits=enforce_generator_limits,
            generator_scaling_method=generator_scaling_method,
        )
        return {"status": "success"}
    except Exception as e:
        return {"status": "error scaling load/generation", "message": str(e)}


@mcp.tool()
def set_bus_index(bus_number: int, index: int) -> Dict[str, Any]:
    """
    Set bus index to bus number entry in bix lookup.

    Args:
        bus_number: External bus number.
        index: Index of bus in Bus table.

    Returns:
        Dict with status and updated boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.set_bus_index(bus_number, index)
        return {"status": "success" if ok else "error setting bus index", "updated": ok}
    except Exception as e:
        return {"status": "error setting bus index", "message": str(e)}


@mcp.tool()
def set_dcbus_index(bus_number: int, index: int) -> Dict[str, Any]:
    """
    Set DC bus index to bus number entry in DC bix lookup.

    Args:
        bus_number: External DC bus number.
        index: Index of DC bus in DC Bus table.

    Returns:
        Dict with status and updated boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.set_dcbus_index(bus_number, index)
        return {"status": "success" if ok else "error setting DC bus index", "updated": ok}
    except Exception as e:
        return {"status": "error setting DC bus index", "message": str(e)}


@mcp.tool()
def set_model_parameters(
    from_bus: int,
    to_bus: int,
    identifier: str,
    sec: int,
    model_name: str,
    param_name: str,
    value: float,
) -> Dict[str, Any]:
    """
    Set the value of a parameter for a specified dynamic simulation model.

    Args:
        from_bus: External bus number at which the component is connected.
        to_bus: External to-bus number, or -1 if not needed.
        identifier: Two-character circuit or component identifier.
        sec: Section number.
        model_name: Name of the dynamic model.
        param_name: Name of the parameter to set (lowercase).
        value: Float value to assign to the parameter.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.set_model_parameters(
            from_bus, to_bus, identifier, sec, model_name, param_name, value
        )
        return {"status": "success" if iret == 0 else "error setting model parameter", "result_code": iret}
    except Exception as e:
        return {"status": "error setting model parameter", "message": str(e)}


@mcp.tool()
def set_selective_edit() -> Dict[str, Any]:
    """
    Set the selective edit flag.

    Returns:
        Dict with status and result.
    """
    try:
        _ensure_pslf()
        res = PslfApis.set_selective_edit()
        return {"status": "success", "result": res}
    except Exception as e:
        return {"status": "error setting selective edit", "message": str(e)}


@mcp.tool()
def set_working_directory(path: str) -> Dict[str, Any]:
    """
    Set the current PSLF working directory.

    Args:
        path: Directory path to set as the current working directory.

    Returns:
        Dict with status and result.
    """
    try:
        _ensure_pslf()
        res = PslfApis.set_working_directory(checked_path(path))
        return {"status": "success", "result": res}
    except Exception as e:
        return {"status": "error setting working directory", "message": str(e)}


@mcp.tool()
def setup_wsm_simulation(
    operation_case_file: str,
    output_dyd_file: str,
    planning_case_file: str,
    planning_dyd_file: str,
    mapping_file: str,
    filter_list_file: str,
) -> Dict[str, Any]:
    """
    Set up a complete WSM dynamic simulation workflow.

    Args:
        operation_case_file: Path to the operations power flow case (.sav).
        output_dyd_file: Path to the .dyd file to create for the operations case.
        planning_case_file: Path to the planning power flow case (.sav).
        planning_dyd_file: Path to the planning dynamics data file (.dyd).
        mapping_file: Path to the generator mapping file.
        filter_list_file: Path to the dynamic model filter list file.

    Returns:
        Dict with status and succeeded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.setup_wsm_simulation(
            checked_path(operation_case_file),
            checked_path(output_dyd_file),
            checked_path(planning_case_file),
            checked_path(planning_dyd_file),
            checked_path(mapping_file),
            checked_path(filter_list_file),
        )
        return {"status": "success" if ok else "error setting up WSM simulation", "succeeded": ok}
    except Exception as e:
        return {"status": "error setting up WSM simulation", "message": str(e)}


@mcp.tool()
def show_case_differences(
    base_case: str,
    change_case: str,
    tolerance: float,
    tolerance_flag: int,
    category_name: str,
    category_variable: str,
    category_type: int = 2,
    direction: int = 1,
    report_file: str = "differences_report.txt",
) -> Dict[str, Any]:
    """
    Report differences between a pair of load flow cases.

    Args:
        base_case: Path to the base .sav case.
        change_case: Path to the change .sav case to compare against.
        tolerance: Tolerance threshold value.
        tolerance_flag: Tolerance interpretation flag.
        category_name: Category name (bus, trans, gens, loads, shunt, svd, dcc, lines, area).
        category_variable: Category variable name corresponding to category_name.
        category_type: 0 for selected item, 2 for totals (default 2).
        direction: 0 for 1 direction, 1 for both directions (default 1).
        report_file: Output report file name (default "differences_report.txt").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.show_case_differences(
            checked_path(base_case),
            checked_path(change_case),
            tolerance,
            tolerance_flag,
            category_name,
            category_variable,
            category_type,
            direction,
            checked_path(report_file),
        )
        return {"status": "success" if iret == 0 else "error comparing cases", "result_code": iret}
    except Exception as e:
        return {"status": "error comparing cases", "message": str(e)}


@mcp.tool()
def shunt_index(
    from_bus: int,
    to_bus: int,
    ck: str,
    identifier: str,
    sec: int,
    status: int = -1,
) -> Dict[str, Any]:
    """
    Return the index of the record that describes a line-connected or bus-connected shunt.

    Args:
        from_bus: External from-bus number.
        to_bus: External to-bus number for line-connected shunt, or -1 for bus-connected shunt.
        ck: Two-character circuit identifier (use "**" for first match).
        identifier: Two-character component identifier (use "**" for first match).
        sec: Section number for transmission line.
        status: Status behavior (-1 unchanged, 0 open, 1 close, 2 bypass, 3 toggle; default -1).

    Returns:
        Dict with status and shunt_index.
    """
    try:
        _ensure_pslf()
        idx = PslfApis.shunt_index(from_bus, to_bus, ck, identifier, sec, status)
        return {"status": "success", "shunt_index": idx}
    except Exception as e:
        return {"status": "error looking up shunt_index", "message": str(e)}


@mcp.tool()
def solve_case_with_options(option: int = 0) -> Dict[str, Any]:
    """
    Solve the powerflow network with explicit start option.

    Args:
        option: 0 to take voltages from case (default), 1 to start from flat start.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.solve_case(option)
        return {"status": "success" if iret == 0 else "error solving case", "result_code": iret}
    except Exception as e:
        return {"status": "error solving case", "message": str(e)}


@mcp.tool()
def substation_internal_index(substation_number: int) -> Dict[str, Any]:
    """
    Return the internal index of a substation record given its external substation number.

    Args:
        substation_number: External substation number.

    Returns:
        Dict with status and substation_index.
    """
    try:
        _ensure_pslf()
        idx = PslfApis.substation_internal_index(substation_number)
        return {"status": "success", "substation_index": idx}
    except Exception as e:
        return {"status": "error looking up substation index", "message": str(e)}


@mcp.tool()
def summary_of_load_flow_by_title_size(
    file: str = "summary_of_load_flow_by_title_size.txt",
) -> Dict[str, Any]:
    """
    Write summary of load flow case title and size to a file.

    Args:
        file: Name of file to receive output (default "summary_of_load_flow_by_title_size.txt").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.summary_of_load_flow_by_title_size(checked_path(file))
        return {"status": "success" if iret == 0 else "error generating title/size summary", "result_code": iret}
    except Exception as e:
        return {"status": "error generating title/size summary", "message": str(e)}


@mcp.tool()
def summary_report(
    report: str = "",
    append: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    Display or write case summary report.

    Args:
        report: Output file path; empty string prints to screen (default "").
        append: Whether to append to the report file (default False).
        selective_output: Whether to use selective output (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report) if report else ""
        iret = PslfApis.summary_report(rf, append, selective_output)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error generating summary report", "message": str(e)}


@mcp.tool()
def tie_area_report(
    report_file: str = "",
    append: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    Display tie line flows between connecting areas.

    Args:
        report_file: Output file path; empty string prints to screen (default "").
        append: Whether to append to the report file (default False).
        selective_output: Whether to use selective output (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report_file) if report_file else ""
        iret = PslfApis.tie_area_report(rf, append, selective_output)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error generating tie area report", "message": str(e)}


@mcp.tool()
def tie_zone_report(
    report_file: str = "",
    append: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    Display tie line flows between connecting zones.

    Args:
        report_file: Output file path; empty string prints to screen (default "").
        append: Whether to append to the report file (default False).
        selective_output: Whether to use selective output (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report_file) if report_file else ""
        iret = PslfApis.tie_zone_report(rf, append, selective_output)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error generating tie zone report", "message": str(e)}


@mcp.tool()
def transfer_data_from_operations_to_planning(
    planning_case: str,
    operation_case_file: str,
    mapping_file: str,
    records_selection: str,
    filter_list_file: str,
) -> Dict[str, Any]:
    """
    Transfer selected data (ba, substation, voltages) from an operations case to a planning case.

    Args:
        planning_case: Path to the planning power flow case (.sav).
        operation_case_file: Path to the operations power flow case (.sav).
        mapping_file: Path to the mapping file.
        records_selection: Comma-separated list of records to transfer (e.g., "[ba, substation, voltages]").
        filter_list_file: Filter criteria string or "none".

    Returns:
        Dict with status and transferred boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.transfer_data_from_operations_to_planning(
            checked_path(planning_case),
            checked_path(operation_case_file),
            checked_path(mapping_file),
            records_selection,
            filter_list_file,
        )
        return {"status": "success" if ok else "error transferring operations data", "transferred": ok}
    except Exception as e:
        return {"status": "error transferring operations data", "message": str(e)}


@mcp.tool()
def transfer_generation_from_operations_to_planning(
    planning_case: str,
    wsm_generation_mapping_file: str,
    group_type: Union[str, int],
    group_number: int,
) -> Dict[str, Any]:
    """
    Transfer generator output and status data from an operations case to a planning case.

    Args:
        planning_case: Path to the planning power flow case (.sav).
        wsm_generation_mapping_file: Path to the WSM generation mapping file.
        group_type: AdjancentGroupType enum name ("AREA", "ZONE", "BALANCING_AUTHORITY") or int.
        group_number: Area, zone, or balancing authority number.

    Returns:
        Dict with status and transferred boolean.
    """
    try:
        _ensure_pslf()
        grp = _resolve_enum("AdjancentGroupType", group_type)
        ok = PslfApis.transfer_generation_from_operations_to_planning(
            checked_path(planning_case),
            checked_path(wsm_generation_mapping_file),
            grp,
            group_number,
        )
        return {"status": "success" if ok else "error transferring generation", "transferred": ok}
    except Exception as e:
        return {"status": "error transferring generation", "message": str(e)}


@mcp.tool()
def validate_operations_planning(
    operations_case: str,
    planning_case: str,
) -> Dict[str, Any]:
    """
    Validate transferred substation and balancing authority data between operations and planning cases.

    Args:
        operations_case: Path to the operations power flow case (.sav).
        planning_case: Path to the planning power flow case (.sav).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.validate_operations_planning(
            checked_path(operations_case), checked_path(planning_case)
        )
        return {"status": "success" if iret >= 0 else "error validating operations/planning", "result_code": iret}
    except Exception as e:
        return {"status": "error validating operations/planning", "message": str(e)}


@mcp.tool()
def volt_report(
    report_file: str = "",
    append: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    Display bus voltage violations.

    Args:
        report_file: Output file path; empty string prints to screen (default "").
        append: Whether to append to the report file (default False).
        selective_output: Whether to use selective output (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report_file) if report_file else ""
        iret = PslfApis.volt_report(rf, append, selective_output)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error generating volt report", "message": str(e)}


@mcp.tool()
def voltage_dependent_capability_curve_solution(
    tolerance: float = 0.01,
    max_iterations: int = 20,
    acceleration_factor: float = 0.8,
) -> Dict[str, Any]:
    """
    Solve the power flow with voltage dependent capability curves modeled for selected generators.

    Args:
        tolerance: Solution tolerance in per unit (default 0.01).
        max_iterations: Maximum number of iterations (default 20).
        acceleration_factor: Acceleration factor between 0 and 1 (default 0.8).

    Returns:
        Dict with status and converged boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.voltage_dependent_capability_curve_solution(
            tolerance, max_iterations, acceleration_factor
        )
        return {"status": "success" if ok else "error solving capability curve", "converged": ok}
    except Exception as e:
        return {"status": "error solving capability curve", "message": str(e)}


@mcp.tool()
def zone_report(
    report_file: str = "",
    append: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    Display zone totals and zone interchange summary.

    Args:
        report_file: Output file path; empty string prints to screen (default "").
        append: Whether to append to the report file (default False).
        selective_output: Whether to use selective output (default False).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report_file) if report_file else ""
        iret = PslfApis.zone_report(rf, append, selective_output)
        return {"status": "success", "result_code": iret}
    except Exception as e:
        return {"status": "error generating zone report", "message": str(e)}


# ------------------------------------------------------------------
# Simulation APIs
# ------------------------------------------------------------------


@mcp.tool()
def run_dytools(file: str) -> Dict[str, Any]:
    """
    Run the DYTools simulation using a .cases file.

    Args:
        file: Path to the .cases file.

    Returns:
        Dict with status and succeeded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.run_dytools(checked_path(file))
        return {"status": "success" if ok else "error running dytools", "succeeded": ok}
    except Exception as e:
        return {"status": "error running dytools", "message": str(e)}


@mcp.tool()
def run_sstools(cases_file: str) -> Dict[str, Any]:
    """
    Run steady state analysis (SSTools) using a .cases file.

    Args:
        cases_file: Path to the .cases file.

    Returns:
        Dict with status and succeeded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.run_sstools(checked_path(cases_file))
        return {"status": "success" if ok else "error running sstools", "succeeded": ok}
    except Exception as e:
        return {"status": "error running sstools", "message": str(e)}


@mcp.tool()
def run_tspf(file: str) -> Dict[str, Any]:
    """
    Run time series powerflow (TSPF) using a .cases file.

    Args:
        file: Path to the .cases file.

    Returns:
        Dict with status and succeeded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.run_tspf(checked_path(file))
        return {"status": "success" if ok else "error running tspf", "succeeded": ok}
    except Exception as e:
        return {"status": "error running tspf", "message": str(e)}


# ------------------------------------------------------------------
# Short Circuit APIs
# ------------------------------------------------------------------


@mcp.tool()
def initialize_shortcircuit() -> Dict[str, Any]:
    """
    Initialize the Fault Analysis Subsystem for short circuit studies.

    Returns:
        Dict with status and result.
    """
    try:
        _ensure_pslf()
        res = PslfApis.initialize_shortcircuit()
        return {"status": "success", "result": res}
    except Exception as e:
        return {"status": "error initializing shortcircuit", "message": str(e)}


@mcp.tool()
def read_sequence_file(file_name: str, new_case: bool = True) -> Dict[str, Any]:
    """
    Read short circuit data from a file in GE short circuit format.

    Args:
        file_name: Path to the sequence data file.
        new_case: True to create a new case (default True).

    Returns:
        Dict with status and loaded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.read_sequence_file(checked_path(file_name), new_case)
        return {"status": "success" if ok else "error reading sequence file", "loaded": ok}
    except Exception as e:
        return {"status": "error reading sequence file", "message": str(e)}


@mcp.tool()
def run_short_circuit_calculations(
    fault_i: int,
    fault_type: Union[str, int] = "THREE_PHASE_FAULT",
    fault_j: int = -1,
    circuit_id: str = "",
    fraction: float = 0.0,
    monitor_buses: Optional[List[int]] = None,
    save_data: bool = True,
    append: bool = False,
    output_file: str = "",
) -> Dict[str, Any]:
    """
    Run short circuit fault calculation.

    Args:
        fault_i: Faulted bus external number.
        fault_type: ScFaultType enum name (default "THREE_PHASE_FAULT") or integer.
        fault_j: Far-end bus external number for line faults (default -1).
        circuit_id: Circuit ID of open/faulted transmission line (default "").
        fraction: Fractional distance [0, 1] from fault_i along line (default 0.0).
        monitor_buses: Optional list of up to 9 bus numbers to monitor.
        save_data: Save short circuit data (default True).
        append: Append output to output_file (default False).
        output_file: Output report file path; empty prints to screen (default "").

    Returns:
        Dict with status and succeeded boolean.
    """
    try:
        _ensure_pslf()
        ft = _resolve_enum("ScFaultType", fault_type)
        of = checked_path(output_file) if output_file else ""
        ok = PslfApis.run_short_circuit_calculations(
            fault_i,
            ft,
            fault_j,
            circuit_id,
            fraction,
            monitor_buses,
            save_data,
            append,
            of,
        )
        return {"status": "success" if ok else "error running short circuit calculation", "succeeded": ok}
    except Exception as e:
        return {"status": "error running short circuit calculation", "message": str(e)}


@mcp.tool()
def write_sequence_file(file_name: str) -> Dict[str, Any]:
    """
    Export sequence data in EPC short circuit data file format.

    Args:
        file_name: Destination file path for sequence data.

    Returns:
        Dict with status and written boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.write_sequence_file(checked_path(file_name))
        return {"status": "success" if ok else "error writing sequence file", "written": ok}
    except Exception as e:
        return {"status": "error writing sequence file", "message": str(e)}


# ------------------------------------------------------------------
# Dynamics APIs
# ------------------------------------------------------------------


@mcp.tool()
def auto_debug_dyn(
    case_file: str,
    dyd_file: str,
    flat_runtime: float,
) -> Dict[str, Any]:
    """
    Debug a dynamic simulation and isolate suspect models causing divergence.

    Args:
        case_file: Path to the power flow .sav file.
        dyd_file: Path to the combined dynamics .dyd file.
        flat_runtime: Number of seconds for which the flat run should not diverge.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.auto_debug_dyn(
            checked_path(case_file), checked_path(dyd_file), flat_runtime
        )
        return {"status": "success" if iret == 0 else "error in auto_debug_dyn", "result_code": iret}
    except Exception as e:
        return {"status": "error in auto_debug_dyn", "message": str(e)}


@mcp.tool()
def clear_dyn_memory() -> Dict[str, Any]:
    """
    Set up and clear memory for dynamics simulation.

    Returns:
        Dict with status and cleared boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.clear_dyn_memory()
        return {"status": "success" if ok else "error clearing dynamics memory", "cleared": ok}
    except Exception as e:
        return {"status": "error clearing dynamics memory", "message": str(e)}


@mcp.tool()
def end_dyn_run() -> Dict[str, Any]:
    """
    End the dynamic simulation run.

    Returns:
        Dict with status and ended boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.end_dyn_run()
        return {"status": "success" if ok else "error ending dynamics run", "ended": ok}
    except Exception as e:
        return {"status": "error ending dynamics run", "message": str(e)}


@mcp.tool()
def init_dyn(
    channel_file: str = "pslf.chf",
    init_report_file: str = "pslf.rep",
    fix_bad_data: bool = True,
    turn_off_unused_models: bool = True,
    in_run_epcl: Optional[str] = None,
    violation_criteria_file: Optional[str] = None,
    load_net: bool = True,
) -> Dict[str, Any]:
    """
    Initialize the dynamic simulation.

    Args:
        channel_file: Name of channel file to receive output channels (default "pslf.chf").
        init_report_file: Name of initial condition report file (default "pslf.rep").
        fix_bad_data: Flag to fix suspected bad data (default True).
        turn_off_unused_models: Flag to turn off unused models (default True).
        in_run_epcl: Optional path to in-run EPCL program.
        violation_criteria_file: Optional path to violation criteria file.
        load_net: Flag to net generators without dynamics models (default True).

    Returns:
        Dict with status and initialized boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.init_dyn(
            checked_path(channel_file),
            checked_path(init_report_file),
            fix_bad_data,
            turn_off_unused_models,
            checked_path(in_run_epcl) if in_run_epcl else None,
            checked_path(violation_criteria_file) if violation_criteria_file else None,
            load_net,
        )
        return {"status": "success" if ok else "error initializing dynamics", "initialized": ok}
    except Exception as e:
        return {"status": "error initializing dynamics", "message": str(e)}


@mcp.tool()
def load_dyd(
    file: str,
    report_file: str = "",
    setup_flag: bool = True,
    sort_flag: bool = True,
    read_mva_flag: bool = True,
) -> Dict[str, Any]:
    """
    Load a dynamic data file (.dyd).

    Args:
        file: Path to the dynamic model data file (.dyd).
        report_file: Optional path for model error report (default "").
        setup_flag: True for new setup, False to append (default True).
        sort_flag: True to sort models (default True).
        read_mva_flag: True to read generator MVA bases (default True).

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        rf = checked_path(report_file) if report_file else ""
        iret = PslfApis.load_dyd(
            checked_path(file), rf, setup_flag, sort_flag, read_mva_flag
        )
        return {"status": "success" if iret >= 0 else "error loading dyd", "result_code": iret}
    except Exception as e:
        return {"status": "error loading dyd", "message": str(e)}


@mcp.tool()
def read_playback_file(
    file: str,
    no_records: int,
    decimation_factor: int,
    scale: int,
) -> Dict[str, Any]:
    """
    Read a file of data to be played in to a PSLF simulation.

    Args:
        file: Path to the CSV playback data file.
        no_records: Number of records to read.
        decimation_factor: Decimation factor.
        scale: Data scaling flag.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.read_playback_file(
            checked_path(file), no_records, decimation_factor, scale
        )
        return {"status": "success" if iret == 0 else "error reading playback file", "result_code": iret}
    except Exception as e:
        return {"status": "error reading playback file", "message": str(e)}


@mcp.tool()
def run_dyn() -> Dict[str, Any]:
    """
    Advance the dynamic simulation to the specified next pause time.

    Returns:
        Dict with status and succeeded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.run_dyn()
        return {"status": "success" if ok else "error running dynamics", "succeeded": ok}
    except Exception as e:
        return {"status": "error running dynamics", "message": str(e)}


@mcp.tool()
def save_dyd(
    file: str,
    print_parameters: bool = False,
    load_status: bool = True,
    sort_flag: bool = True,
    lid: bool = False,
    selective_output: bool = False,
) -> Dict[str, Any]:
    """
    Write dynamics data input file in GEV format.

    Args:
        file: Destination .dyd file path.
        print_parameters: Write parameter names preceding values (default False).
        load_status: Load models in-service flag (default True).
        sort_flag: Sort by area and model type (default True).
        lid: Write models using long identifier (default False).
        selective_output: Selective export option flag (default False).

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        PslfApis.save_dyd(
            checked_path(file),
            print_parameters,
            load_status,
            sort_flag,
            lid,
            selective_output,
        )
        return {"status": "success"}
    except Exception as e:
        return {"status": "error saving dyd", "message": str(e)}


# ------------------------------------------------------------------
# Plot APIs
# ------------------------------------------------------------------


@mcp.tool()
def apply_scaling_offsets() -> Dict[str, Any]:
    """
    Apply scale factors and offsets to raw play-in data.

    Returns:
        Dict with status and num_samples.
    """
    try:
        _ensure_pslf()
        num = PslfApis.apply_scaling_offsets()
        return {"status": "success", "num_samples": num}
    except Exception as e:
        return {"status": "error applying scaling offsets", "message": str(e)}


@mcp.tool()
def channel_to_csv(
    export_header: bool = False,
    use_input_file: bool = False,
    input_file_path: str = "",
    output_file_path: str = "",
) -> Dict[str, Any]:
    """
    Retrieve user-defined or all channel data to a CSV file.

    Args:
        export_header: True for column headers, False for row-wise headers (default False).
        use_input_file: True to export only channels in input_file_path (default False).
        input_file_path: Path to input channel selection file (default "").
        output_file_path: Path to output CSV file (default "").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        in_p = checked_path(input_file_path) if input_file_path else ""
        out_p = checked_path(output_file_path) if output_file_path else ""
        iret = PslfApis.channel_to_csv(export_header, use_input_file, in_p, out_p)
        return {"status": "success" if iret >= 0 else "error exporting channel to CSV", "result_code": iret}
    except Exception as e:
        return {"status": "error exporting channel to CSV", "message": str(e)}


@mcp.tool()
def channel_to_csv_xml(
    input_file_path: str,
    file_format: Union[str, int] = "CSV",
    output_file_path: str = "",
) -> Dict[str, Any]:
    """
    Retrieve user-defined channel data to CSV, XML, or both formats.

    Args:
        input_file_path: Path to input file containing channel descriptions.
        file_format: FileFormat enum name ("CSV", "XML", "CSV_XML") or integer (default "CSV").
        output_file_path: Optional output file path (default "").

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        ff = _resolve_enum("FileFormat", file_format)
        out_p = checked_path(output_file_path) if output_file_path else ""
        iret = PslfApis.channel_to_csv_xml(checked_path(input_file_path), ff, out_p)
        return {"status": "success" if iret >= 0 else "error exporting channel to CSV/XML", "result_code": iret}
    except Exception as e:
        return {"status": "error exporting channel to CSV/XML", "message": str(e)}


@mcp.tool()
def convert_acf_to_chf(file_name: str) -> Dict[str, Any]:
    """
    Convert an ASCII (.acf) channel file to binary (.chf) format.

    Args:
        file_name: Path to the .acf file.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.convert_acf_to_chf(checked_path(file_name))
        return {"status": "success" if iret >= 0 else "error converting acf to chf", "result_code": iret}
    except Exception as e:
        return {"status": "error converting acf to chf", "message": str(e)}


@mcp.tool()
def convert_chf_to_acf(
    file_name: str,
    channel_types: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Convert a binary (.chf) channel file to ASCII (.acf) format.

    Args:
        file_name: Path to the output .acf file.
        channel_types: Optional list of channel types to write.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.convert_chf_to_acf(checked_path(file_name), channel_types)
        return {"status": "success" if iret == 0 else "error converting chf to acf", "result_code": iret}
    except Exception as e:
        return {"status": "error converting chf to acf", "message": str(e)}


@mcp.tool()
def cross_plot(
    channel_files_array: List[str],
    plot_file_path: str,
    output_file_path: str,
) -> Dict[str, Any]:
    """
    Cross plot channels from multiple channel files and export the plot.

    Args:
        channel_files_array: List of .chf channel data file paths.
        plot_file_path: Path to an existing plot definition file.
        output_file_path: Output file path (.png or .pdf).

    Returns:
        Dict with status and exported boolean.
    """
    try:
        _ensure_pslf()
        chfs = [checked_path(p) for p in channel_files_array]
        ok = PslfApis.cross_plot(
            chfs, checked_path(plot_file_path), checked_path(output_file_path)
        )
        return {"status": "success" if ok else "error creating cross plot", "exported": ok}
    except Exception as e:
        return {"status": "error creating cross plot", "message": str(e)}


@mcp.tool()
def dytools_plot(cases_file: str) -> Dict[str, Any]:
    """
    Generate plots for output channel files from a PSLF dynamic simulation.

    Args:
        cases_file: Path to the .cases file.

    Returns:
        Dict with status and succeeded boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.dytools_plot(checked_path(cases_file))
        return {"status": "success" if ok else "error running dytools_plot", "succeeded": ok}
    except Exception as e:
        return {"status": "error running dytools_plot", "message": str(e)}


@mcp.tool()
def export_plot_file(plot_file: str, destination: str) -> Dict[str, Any]:
    """
    Export an existing plot file (.plt or .pltx) to a PNG or PDF output file.

    Args:
        plot_file: Path to the existing .plt or .pltx file.
        destination: Output image or PDF file path.

    Returns:
        Dict with status and exported boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.export_plot_file(
            checked_path(plot_file), checked_path(destination)
        )
        return {"status": "success" if ok else "error exporting plot file", "exported": ok}
    except Exception as e:
        return {"status": "error exporting plot file", "message": str(e)}


@mcp.tool()
def get_channel_values(
    plot_num: int,
    identifier: str,
    chan_type: str,
    size: int,
    to: int = 0,
) -> Dict[str, Any]:
    """
    Retrieve abscissa and ordinate values for a selected channel curve.

    Args:
        plot_num: Plot number of the channel.
        identifier: ID of the channel.
        chan_type: Type of the channel (e.g., "vbus").
        size: Number of values to retrieve.
        to: To-bus number for branch channels (default 0).

    Returns:
        Dict with status, channel_index, abscissa, and ordinate lists.
    """
    try:
        _ensure_pslf()
        from PslfPython.plot.plot_dimensions import PlotDimensions

        plotd = PlotDimensions(size)
        idx = PslfApis.get_channel_values(plot_num, identifier, chan_type, size, to)
        if idx == -1:
            return {"status": "error channel not found", "channel_index": -1, "abscissa": [], "ordinate": []}
        return {
            "status": "success",
            "channel_index": idx,
            "abscissa": list(plotd.abscissa[:size]),
            "ordinate": list(plotd.ordinate[:size]),
        }
    except Exception as e:
        return {"status": "error getting channel values", "message": str(e)}


@mcp.tool()
def get_channel_values_sorted(
    plot_num: int,
    identifier: str,
    chan_type: str,
    size: int,
    to: int = 0,
    sort_flag: int = 0,
    time_flag: int = 0,
    filter_flag: int = 0,
) -> Dict[str, Any]:
    """
    Retrieve sorted abscissa and ordinate values for a selected channel curve.

    Args:
        plot_num: Plot number of the channel.
        identifier: ID of the channel.
        chan_type: Type of the channel.
        size: Number of values to retrieve.
        to: To-bus number for branch channels (default 0).
        sort_flag: 0 for low-to-high (default), 1 for high-to-low.
        time_flag: 0 for seconds (default), 1 for delta time, 2 for cumulative time.
        filter_flag: 0 to include all values (default), 1 to ignore duplicate time steps.

    Returns:
        Dict with status, channel_index, abscissa, and ordinate lists.
    """
    try:
        _ensure_pslf()
        from PslfPython.plot.plot_dimensions import PlotDimensions

        plotd = PlotDimensions(size)
        idx = PslfApis.get_channel_values_sorted(
            plot_num, identifier, chan_type, size, to, sort_flag, time_flag, filter_flag
        )
        if idx == -1:
            return {"status": "error channel not found", "channel_index": -1, "abscissa": [], "ordinate": []}
        return {
            "status": "success",
            "channel_index": idx,
            "abscissa": list(plotd.abscissa[:size]),
            "ordinate": list(plotd.ordinate[:size]),
        }
    except Exception as e:
        return {"status": "error getting sorted channel values", "message": str(e)}


@mcp.tool()
def get_channel_values_with_lid(
    long_id: str,
    identifier: str,
    channel_type: str,
    size: int,
) -> Dict[str, Any]:
    """
    Retrieve abscissa and ordinate values for a selected channel curve using long identifier.

    Args:
        long_id: Long identifier of the channel.
        identifier: ID of the channel.
        channel_type: Type of the channel.
        size: Number of values to retrieve.

    Returns:
        Dict with status, channel_index, abscissa, and ordinate lists.
    """
    try:
        _ensure_pslf()
        from PslfPython.plot.plot_dimensions import PlotDimensions

        plotd = PlotDimensions(size)
        idx = PslfApis.get_channel_values_with_lid(
            long_id, identifier, channel_type, size
        )
        if idx == -1:
            return {"status": "error channel not found", "channel_index": -1, "abscissa": [], "ordinate": []}
        return {
            "status": "success",
            "channel_index": idx,
            "abscissa": list(plotd.abscissa[:size]),
            "ordinate": list(plotd.ordinate[:size]),
        }
    except Exception as e:
        return {"status": "error getting channel values with lid", "message": str(e)}


@mcp.tool()
def get_points_size() -> Dict[str, Any]:
    """
    Retrieve the size of plot points for initializing PlotDimensions.

    Returns:
        Dict with status and points_size.
    """
    try:
        _ensure_pslf()
        sz = PslfApis.get_points_size()
        return {"status": "success", "points_size": sz}
    except Exception as e:
        return {"status": "error getting points size", "message": str(e)}


@mcp.tool()
def load_ascii_channel_file(file_name: str) -> Dict[str, Any]:
    """
    Load an ASCII channel file (.acf).

    Args:
        file_name: Path to the .acf file.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.load_ascii_channel_file(checked_path(file_name))
        return {"status": "success" if iret >= 0 else "error loading ascii channel file", "result_code": iret}
    except Exception as e:
        return {"status": "error loading ascii channel file", "message": str(e)}


@mcp.tool()
def load_channel_file(file_name: str) -> Dict[str, Any]:
    """
    Load a binary channel file (.chf).

    Args:
        file_name: Path to the .chf file.

    Returns:
        Dict with status and num_points_or_error_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.load_channel_file(checked_path(file_name))
        return {"status": "success" if iret >= 0 else "error loading channel file", "result_code": iret}
    except Exception as e:
        return {"status": "error loading channel file", "message": str(e)}


@mcp.tool()
def load_multiple_channel_files(
    files: List[str],
    bus_numbers: Optional[List[int]] = None,
    lid_array: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Select curves from multiple binary channel files (.chf).

    Args:
        files: List of .chf file paths to load.
        bus_numbers: Optional list of bus numbers matching files length.
        lid_array: Optional list of LID values matching files length.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        paths = [checked_path(f) for f in files]
        iret = PslfApis.load_multiple_channel_files(
            paths,
            bus_numbers if bus_numbers is not None else [],
            lid_array if lid_array is not None else [],
        )
        return {"status": "success" if iret == 0 else "error loading multiple channel files", "result_code": iret}
    except Exception as e:
        return {"status": "error loading multiple channel files", "message": str(e)}


@mcp.tool()
def plot_calc(type_variable: str) -> Dict[str, Any]:
    """
    Calculate minimum and maximum values for a channel variable type.

    Args:
        type_variable: Channel type variable to analyze (e.g., "vt", "it").

    Returns:
        Dict with status.
    """
    try:
        _ensure_pslf()
        PslfApis.plot_calc(type_variable)
        return {"status": "success"}
    except Exception as e:
        return {"status": "error running plot_calc", "message": str(e)}


@mcp.tool()
def plot_get(var_number: int) -> Dict[str, Any]:
    """
    Return a plot statistic or extrema value computed by plot_calc().

    Args:
        var_number: Quantity selector integer (1-39).

    Returns:
        Dict with status and value.
    """
    try:
        _ensure_pslf()
        val = PslfApis.plot_get(var_number)
        return {"status": "success", "value": val}
    except Exception as e:
        return {"status": "error running plot_get", "message": str(e)}


@mcp.tool()
def reduce_channel_file(file_name: str) -> Dict[str, Any]:
    """
    Reduce the number of channels in a data file and place results in a new compressed .chf file.

    Args:
        file_name: Path to the new compressed .chf file to save.

    Returns:
        Dict with status and result_code.
    """
    try:
        _ensure_pslf()
        iret = PslfApis.reduce_channel_file(checked_path(file_name))
        return {"status": "success" if iret >= 0 else "error reducing channel file", "result_code": iret}
    except Exception as e:
        return {"status": "error reducing channel file", "message": str(e)}


@mcp.tool()
def update_channel_file(destination: str) -> Dict[str, Any]:
    """
    Save the updated plot data in the working tables to a .chf channel file.

    Args:
        destination: Path to the destination .chf file.

    Returns:
        Dict with status and updated boolean.
    """
    try:
        _ensure_pslf()
        ok = PslfApis.update_channel_file(checked_path(destination))
        return {"status": "success" if ok else "error updating channel file", "updated": ok}
    except Exception as e:
        return {"status": "error updating channel file", "message": str(e)}


# ------------------------------------------------------------------
# Edit Table Access Tools
# ------------------------------------------------------------------

_EDIT_TABLES: Dict[str, Tuple[str, str, bool]] = {
    # Powerflow
    "Area": ("PslfPython.powerflow.area", "Area", False),
    "BalancingAuthority": ("PslfPython.powerflow.balancing_authority", "BalancingAuthority", False),
    "Bixst": ("PslfPython.powerflow.bixst", "Bixst", False),
    "BranchInterface": ("PslfPython.powerflow.branch_interface", "InterfaceBranch", False),
    "Bus": ("PslfPython.powerflow.bus", "Bus", False),
    "CaseParameters": ("PslfPython.powerflow.case_parameters", "CaseParameters", True),
    "Datamaintainer": ("PslfPython.powerflow.datamaintainer", "Datamaintainer", False),
    "DCBixst": ("PslfPython.powerflow.dc_bixst", "DCBixst", False),
    "DCBus": ("PslfPython.powerflow.dc_bus", "DCBus", False),
    "DCConverter": ("PslfPython.powerflow.dc_converter", "DCConverter", False),
    "DCLine": ("PslfPython.powerflow.dc_line", "DCLine", False),
    "Flox": ("PslfPython.powerflow.flox", "Flox", False),
    "Gcd": ("PslfPython.powerflow.gcd", "Gcd", False),
    "Generator": ("PslfPython.powerflow.generator", "Generator", False),
    "Interface": ("PslfPython.powerflow.interface", "Interface", False),
    "InterfaceElement": ("PslfPython.powerflow.interface_element", "InterfaceElement", False),
    "Load": ("PslfPython.powerflow.load", "Load", False),
    "MismatchDataRecord": ("PslfPython.powerflow.mismatch_data_record", "MismatchDataRecord", False),
    "MismatchSummaryRecord": ("PslfPython.powerflow.mismatch_summary_record", "MismatchSummaryRecord", True),
    "Owner": ("PslfPython.powerflow.owner", "Owner", False),
    "Motor": ("PslfPython.powerflow.motor", "Motor", False),
    "Ppc": ("PslfPython.powerflow.ppc", "Ppc", False),
    "Qtable": ("PslfPython.powerflow.qtable", "Qtable", False),
    "Secdd": ("PslfPython.powerflow.secdd", "Secdd", False),
    "Shunt": ("PslfPython.powerflow.shunt", "Shunt", False),
    "SolutionParameters": ("PslfPython.powerflow.solution_parameters", "SolutionParameters", True),
    "Substation": ("PslfPython.powerflow.substation", "Substation", False),
    "Svd": ("PslfPython.powerflow.svd", "Svd", False),
    "Transaction": ("PslfPython.powerflow.transaction", "Transaction", False),
    "Transformer": ("PslfPython.powerflow.transformer", "Transformer", False),
    "Tztab": ("PslfPython.powerflow.tztab", "Tztab", False),
    "VoltageSourceConverter": ("PslfPython.powerflow.voltage_source_converter", "VoltageSourceConverter", False),
    "Zone": ("PslfPython.powerflow.zone", "Zone", False),
    "PowerflowSolutionParameters": ("PslfPython.powerflow.powerflow_solution_parameters", "PowerflowSolutionParameters", True),
    # Short Circuit
    "FaultParameter": ("PslfPython.short_circuit.fault_parameter", "FaultParameter", True),
    "GeneratorSequence": ("PslfPython.short_circuit.generator_sequence", "GeneratorSequence", False),
    "LoadSequence": ("PslfPython.short_circuit.load_sequence", "LoadSequence", False),
    "SeccpSequence": ("PslfPython.short_circuit.seccp_sequence", "SeccpSequence", False),
    "SecddSequence": ("PslfPython.short_circuit.secdd_sequence", "SecddSequence", False),
    "ShuntSequence": ("PslfPython.short_circuit.shunt_sequence", "ShuntSequence", False),
    "SvdSequence": ("PslfPython.short_circuit.svd_sequence", "SvdSequence", False),
    "TransformerSequence": ("PslfPython.short_circuit.transformer_sequence", "TransformerSequence", False),
    "InverterSequence": ("PslfPython.short_circuit.inverter_sequence", "InverterSequence", False),
    # Dynamics
    "ChannelHead": ("PslfPython.dynamics.channel_head", "ChannelHead", False),
    "DynamicsParameters": ("PslfPython.dynamics.dynamics_parameters", "DynamicsParameters", True),
    "DynamicsParametersExt": ("PslfPython.dynamics.dynamics_parameters_ext", "DynamicsParametersExt", True),
    "GeneratorInitialConditions": ("PslfPython.dynamics.generator_initial_conditions", "GeneratorInitialConditions", False),
    "Model": ("PslfPython.dynamics.model", "Model", False),
    "ModelLibrary": ("PslfPython.dynamics.model_library", "ModelLibrary", False),
    "NetworkBusVariables": ("PslfPython.dynamics.network_bus_variables", "NetworkBusVariables", False),
    # Plot
    "Channel": ("PslfPython.plot.channel", "Channel", False),
    "PlotParameters": ("PslfPython.plot.plot_parameters", "PlotParameters", True),
    "Selx": ("PslfPython.plot.selx", "Selx", False),
    # SSDY Tools
    "SstDyt": ("PslfPython.ssdy_tools.ssdy_tools", "SstDyt", True),
    # GMD
    "ConstantEField": ("PslfPython.gmd.constant_e_field", "ConstantEField", True),
    "EField": ("PslfPython.gmd.e_field", "EField", False),
    "GeoMagneticDisturbanceParameters": ("PslfPython.gmd.geo_magnetic_disturbance_parameters", "GeoMagneticDisturbanceParameters", True),
    "Secddg": ("PslfPython.gmd.secddg", "Secddg", False),
    "Shuntg": ("PslfPython.gmd.shuntg", "Shuntg", False),
    "Trang": ("PslfPython.gmd.trang", "Trang", False),
    # Transmission Line Constants
    "Cable": ("PslfPython.transmission_line_constants.cable", "Cable", False),
    "Conductor": ("PslfPython.transmission_line_constants.conductor", "Conductor", False),
    "Line": ("PslfPython.transmission_line_constants.line", "Line", False),
    "PoleGeometry": ("PslfPython.transmission_line_constants.pole_geometry", "PoleGeometry", True),
    "Rating": ("PslfPython.transmission_line_constants.rating", "Rating", True),
    "Resistance": ("PslfPython.transmission_line_constants.resistance", "Resistance", True),
    # Economic Dispatch
    "AreaDispatch": ("PslfPython.economic_dispatch.area_dispatch", "AreaDispatch", False),
    "GeneratorDispatch": ("PslfPython.economic_dispatch.generator_dispatch", "GeneratorDispatch", False),
    "GroupDispatch": ("PslfPython.economic_dispatch.group_dispatch", "GroupDispatch", False),
    # Miscellaneous
    "Mailbox": ("PslfPython.miscellaneous.mailbox", "Mailbox", True),
    "Ret": ("PslfPython.miscellaneous.ret", "Ret", True),
    "SelectorBeginningNumber": ("PslfPython.miscellaneous.selector_beginning_numbers", "SelectorBeginningNumber", False),
    "SelectorEndingNumber": ("PslfPython.miscellaneous.selector_ending_numbers", "SelectorEndingNumber", False),
}


def _get_table_obj(table_name: str, index: int = 0) -> Any:
    """Instantiate a PSLF Edit Table record or singleton by name."""
    import importlib

    if table_name not in _EDIT_TABLES:
        raise ValueError(
            f"Unknown edit table {table_name!r}. Call list_edit_tables() for valid names."
        )
    mod_path, cls_name, is_singleton = _EDIT_TABLES[table_name]
    mod = importlib.import_module(mod_path)
    cls = getattr(mod, cls_name)
    return cls() if is_singleton else cls(index)


@mcp.tool()
def list_edit_tables() -> Dict[str, Any]:
    """
    List all supported PSLF Edit Table names across Powerflow, Short Circuit, Dynamics, Plot, SSDY, GMD, TLC, Economic Dispatch, and Miscellaneous modules.

    Returns:
        Dict with status and edit_tables list.
    """
    return {"status": "success", "edit_tables": sorted(_EDIT_TABLES.keys())}


@mcp.tool()
def get_edit_table_properties(
    table_name: str,
    properties: List[str],
    index: int = 0,
) -> Dict[str, Any]:
    """
    Read one or more properties from a PSLF Edit Table record or singleton.

    Args:
        table_name: Name of the edit table (call list_edit_tables() for valid names).
        properties: List of property names to read.
        index: Zero-based record index (ignored for singleton tables; default 0).

    Returns:
        Dict with status and properties dictionary.
    """
    try:
        _ensure_pslf()
        obj = _get_table_obj(table_name, index)
        data: Dict[str, Any] = {}
        for prop in properties:
            val = getattr(obj, prop)
            if type(val).__name__ == "UUID":
                val = str(val)
            data[prop] = val
        return {"status": "success", "properties": data}
    except Exception as e:
        return {"status": "error reading edit table properties", "message": str(e)}


@mcp.tool()
def set_edit_table_properties(
    table_name: str,
    updates: Dict[str, Any],
    index: int = 0,
) -> Dict[str, Any]:
    """
    Update one or more properties on a PSLF Edit Table record or singleton.

    Args:
        table_name: Name of the edit table (call list_edit_tables() for valid names).
        updates: Dictionary mapping property names to new values.
        index: Zero-based record index (ignored for singleton tables; default 0).

    Returns:
        Dict with status and updated property names list.
    """
    try:
        _ensure_pslf()
        obj = _get_table_obj(table_name, index)
        for prop, val in updates.items():
            setattr(obj, prop, val)
        return {"status": "success", "updated": list(updates.keys())}
    except Exception as e:
        return {"status": "error updating edit table properties", "message": str(e)}


if __name__ == "__main__":
    mcp.run(transport="stdio")
