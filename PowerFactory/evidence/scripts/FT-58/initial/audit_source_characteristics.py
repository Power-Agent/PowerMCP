"""Offline source audit: parse data only; never import the author generator."""
import ast
import hashlib
import json
import math
from pathlib import Path
import sys
from datetime import datetime,timezone
import uuid

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'seed'))
import lab_linear_transformer_plan as author
import lab_lossy_linear_plan as lossy
from characteristics import author_table,current,excitation_reactance,sinusoidal_rms


def build():
    tables,source=author.source_tables(HERE/'seed')
    tree=ast.parse((HERE/'seed'/author.SOURCE_FILE).read_text(encoding='utf-8-sig'))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='poly_to_rms_table')
    source_fn=ast.get_source_segment((HERE/'seed'/author.SOURCE_FILE).read_text(encoding='utf-8-sig'),fn)
    rows=[]
    for c in lossy.profiles(HERE/'seed')['controls']:
        if c['loss_sample']!='mid' or c['family']=='physical_delta':continue
        xmlin=excitation_reactance(c)
        for psi0 in (1.2,1.225,1.25):
            for air_multiplier in (1.,1.5,2.):
                air=air_multiplier*c['uk']/100
                amps,flux=author_table(xmlin,air,psi0)
                comparisons=[]
                for peak in (1.2,1.35,1.5):
                    # Preserve both interpretations rather than forcing sqrt(2)
                    # or fitting a scale to make the source table look like RMS.
                    coarse=sinusoidal_rms(peak,xmlin,air,psi0,2048)
                    fine=sinusoidal_rms(peak,xmlin,air,psi0,4096)
                    comparisons.append(dict(peak_flux=peak,source_scalar_current=current(peak,xmlin,air,psi0),
                        integrated_current_rms=fine,quadrature_change=abs(fine-coarse),
                        rms_if_voltage_label_is_rms=sinusoidal_rms(math.sqrt(2)*peak,xmlin,air,psi0,4096)))
                rows.append(dict(profile=c['id'],psi0=psi0,xmair=air,xmlin=xmlin,satcur=amps,satflux=flux,comparisons=comparisons))
    return dict(success=True,validation_passed=False,scope='Offline source/characteristic audit only',
        source=source,source_function=source_fn,source_function_sha256=hashlib.sha256(source_fn.encode()).hexdigest(),
        rows=rows,defaults_changed=False,creator_support_changed=False,
        disclosures=['Scalar source recipe is preserved, not certified as an RMS integral.',
            'No PF calls or physical saturation/inrush/remanence/hysteresis validation.',
            'Deterministic corners/midpoints are not exact RNG-stream reproduction of the author generator.'])


if __name__=='__main__':
    folder=HERE/'offline_results';folder.mkdir(exist_ok=True)
    output=folder/('SOURCE_CHARACTERISTIC_AUDIT_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]+'.json')
    output.write_text(json.dumps(build(),indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(output)
