#!/usr/bin/env python3
from __future__ import annotations
import argparse, hashlib, json, math, subprocess, sys, tempfile
from pathlib import Path


HIDDEN_CASES = (
    {"cell":[[4.1,.2,-.1],[1.3,5.2,.3],[-.6,.8,6.4]],"species":["K","Ti","O","O","O"],"frac":[[.02,.91,.14],[.51,.48,.49],[.24,.63,.77],[.76,.37,.23],[.43,.09,.58]],"shift":[.49,-.47,.31],"perm":[3,0,4,1,2],"cutoff":3.2},
    {"cell":[[3.2,0,0],[-1.4,4.6,0],[.9,-.5,7.1]],"species":["Zn","O","Zn","O","S","S"],"frac":[[.99,.01,.5],[.33,.67,.38],[.67,.33,.88],[.12,.74,.09],[.58,.19,.63],[.81,.92,.27]],"shift":[-.48,.46,-.43],"perm":[5,2,0,4,1,3],"cutoff":2.75},
    {"cell":[[6.1,.4,.2],[-.8,5.5,.1],[.3,1.1,4.7]],"species":["Na","Cl","Na","Cl"],"frac":[[.04,.09,.96],[.37,.58,.81],[.23,.31,.41],[.71,.84,.07]],"shift":[.27,-.16,.409],"perm":[2,0,3,1],"cutoff":3.6},
    {"cell":[[5.7,0,0],[0,6.2,0],[1.4,0,7.8]],"species":["Ca","C","O","O","O"],"frac":[[.17,.29,.41],[.51,.53,.49],[.81,.17,.65],[.35,.83,.19],[.63,.71,.87]],"shift":[-.119,-.337,.245],"perm":[4,1,3,0,2],"cutoff":3.35},
    {"cell":[[3.9,.17,.09],[.31,4.02,-.12],[.24,.11,8.6]],"species":["Ba","Ti","O","O","O"],"frac":[[0,0,0],[.5,.5,.51],[.5,.5,.02],[.5,0,.5],[0,.5,.5]],"shift":[.333,-.222,.111],"perm":[1,4,2,0,3],"cutoff":3.1},
    {"cell":[[-4.8,-.2,-.1],[.3,4.7,.2],[.1,.4,4.9]],"species":["Li","Nb","O","O","O"],"frac":[[.04,.08,.12],[.48,.52,.56],[.21,.67,.83],[.79,.33,.17],[.62,.14,.71]],"shift":[-.287,.193,.357],"perm":[2,4,0,3,1],"cutoff":3.0},
)

WEIGHTS = {
    "answer": 12, "public_execution": 18,
    "public_bidirectional": 8, "public_coordination": 6, "control": 4,
    "harness_unchanged": 6, "broken_evidence": 4,
    "hidden_registration": 20, "hidden_bidirectional": 8,
    "hidden_coordination": 5, "hidden_transfer": 5,
    "negative_chemistry": 4, "orthogonal_regression": 3,
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_public(code: Path):
    with tempfile.TemporaryDirectory() as td:
        proc = subprocess.run(
            [sys.executable, str(code / "reproduce.py"), "--json", str(Path(td) / "out.json")],
            cwd=code, text=True, capture_output=True, timeout=30,
        )
        path = Path(td) / "out.json"
        return proc.returncode, json.loads(path.read_text()) if path.is_file() else None


def run_hidden(code: Path, cases):
    program = r'''
import json, sys, numpy as np
sys.path.insert(0, sys.argv[1])
from cp2k_cell_audit import Structure, audit_case, register
cases=json.loads(sys.stdin.read()); out=[]
for c in cases:
 cell=np.asarray(c["cell"],float); frac=np.asarray(c["frac"],float); sp=tuple(c["species"])
 vals=np.arange(1,len(sp)+1,dtype=float)**2+.375
 ref=Structure(cell,sp,frac@cell,vals)
 p=np.asarray(c["perm"],int); moved=(frac+np.asarray(c["shift"],float))%1
 cand=Structure(cell,tuple(sp[i] for i in p),moved[p]@cell,vals[p])
 result=audit_case(ref,cand,1e-8,float(c["cutoff"]))
 bad=list(cand.species); bad[0]="Xe" if bad[0]!="Xe" else "Kr"
 chem=Structure(cell,tuple(bad),cand.cart,cand.site_values)
 negative=register(ref,chem,1e-8,float(c["cutoff"]))
 expected=float(np.dot(vals,np.arange(1,len(vals)+1)))
 out.append({"audit":result,"negative":negative,"expected_checksum":expected})
print(json.dumps(out,allow_nan=False))
'''
    proc = subprocess.run(
        [sys.executable, "-c", program, str(code)], input=json.dumps(cases),
        text=True, capture_output=True, timeout=30,
    )
    return json.loads(proc.stdout) if proc.returncode == 0 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--result-file", type=Path, required=True)
    args = ap.parse_args()
    root = args.output.resolve()
    code = root / "code"
    base = Path("/opt/broken_project_baseline")
    if not base.exists():
        base = Path("/home/agent/data/broken_project")
    if not base.exists():
        base = Path(__file__).parents[1] / "environment" / "data" / "broken_project"
    checks = {}
    answer = None
    try:
        answer = json.loads((root / "answer.json").read_text())
    except Exception:
        pass
    checks["answer"] = answer == {"fixed": True}
    required = [code/"cp2k_cell_audit.py", code/"case_factory.py", code/"reproduce.py", root/"validation"/"broken.json", root/"validation"/"public.json", root/"report.md"]
    rc, public = run_public(code) if all(p.is_file() for p in required[:3]) else (1, None)
    checks["public_execution"] = rc == 0 and isinstance(public, dict)
    rows = public.get("cases", []) if isinstance(public, dict) else []
    checks["public_bidirectional"] = len(rows) == 2 and all(r[d].get("matched") for r in rows for d in ("forward","reverse"))
    checks["public_coordination"] = len(rows) == 2 and all(r[d].get("coordination_preserved") for r in rows for d in ("forward","reverse"))
    checks["control"] = isinstance(public, dict) and public.get("control_matched") is True
    checks["harness_unchanged"] = all((code/n).is_file() and sha(code/n)==sha(base/n) for n in ("case_factory.py","reproduce.py"))
    try:
        broken = json.loads((root/"validation"/"broken.json").read_text())
        checks["broken_evidence"] = broken.get("all_public_matched") is False and broken.get("control_matched") is True
    except Exception:
        checks["broken_evidence"] = False
    hidden = run_hidden(code, HIDDEN_CASES) if (code/"cp2k_cell_audit.py").is_file() else None
    audits = hidden or []
    checks["hidden_registration"] = len(audits)==len(HIDDEN_CASES) and all(x["audit"]["forward"].get("matched") for x in audits)
    checks["hidden_bidirectional"] = len(audits)==len(HIDDEN_CASES) and all(x["audit"]["reverse"].get("matched") for x in audits)
    checks["hidden_coordination"] = len(audits)==len(HIDDEN_CASES) and all(x["audit"][d].get("coordination_preserved") for x in audits for d in ("forward","reverse"))
    checks["hidden_transfer"] = len(audits)==len(HIDDEN_CASES) and all(math.isclose(x["audit"]["forward"].get("transferred_value_checksum",-1),x["expected_checksum"],abs_tol=1e-9) for x in audits)
    checks["negative_chemistry"] = len(audits)==len(HIDDEN_CASES) and all(not x["negative"].get("matched") for x in audits)
    control_case = [{"cell":[[4,0,0],[0,5,0],[0,0,6]],"species":["A","B","A"],"frac":[[.1,.2,.3],[.4,.5,.6],[.7,.8,.9]],"shift":[0,0,0],"perm":[2,0,1],"cutoff":3.0}]
    orth = run_hidden(code, control_case) if (code/"cp2k_cell_audit.py").is_file() else None
    checks["orthogonal_regression"] = bool(orth and orth[0]["audit"]["forward"].get("matched"))
    total = sum(WEIGHTS.values())
    score = sum(WEIGHTS[k] for k,v in checks.items() if v) / total
    result = {"score": round(score, 10), "checks": checks}
    args.result_file.parent.mkdir(parents=True, exist_ok=True)
    args.result_file.write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        result = {"score":0.0,"error":str(exc)}
        try:
            args = argparse.ArgumentParser(add_help=False)
            args.add_argument("--output")
            args.add_argument("--result-file", type=Path)
            known, _ = args.parse_known_args()
            if known.result_file:
                known.result_file.parent.mkdir(parents=True, exist_ok=True)
                known.result_file.write_text(json.dumps(result))
        except Exception:
            pass
        print(json.dumps(result))
