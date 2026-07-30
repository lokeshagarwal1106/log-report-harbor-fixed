from __future__ import annotations
import json, shutil, subprocess, sys
from pathlib import Path


def main():
    out = (Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent).resolve()
    source = Path("/home/agent/data/broken_project")
    if not source.exists():
        source = (Path(__file__).parents[1] / "environment" / "data" / "broken_project").resolve()
    code = out / "code"
    validation = out / "validation"
    code.mkdir(parents=True, exist_ok=True)
    validation.mkdir(parents=True, exist_ok=True)
    for name in ("case_factory.py", "reproduce.py"):
        shutil.copy2(source / name, code / name)
    broken = (source / "cp2k_cell_audit.py").read_text(encoding="utf-8")
    old = (
        "fractional = np.linalg.solve(np.asarray(cell, dtype=float), flat.T).T\n"
        "    fractional -= np.rint(fractional)\n"
        "    return (fractional @ cell).reshape(original_shape)"
    )
    new = (
        "fractional = np.linalg.solve(np.asarray(cell, dtype=float).T, flat.T).T\n"
        "    fractional -= np.rint(fractional)\n"
        "    return (fractional @ cell).reshape(original_shape)"
    )
    if broken.count(old) != 1:
        raise RuntimeError("broken source no longer contains the isolated convention regression")
    (code / "cp2k_cell_audit.py").write_text(broken.replace(old, new), encoding="utf-8")
    subprocess.run([sys.executable, str(source / "reproduce.py"), "--json", str(validation / "broken.json")], cwd=source, check=False)
    subprocess.run([sys.executable, str(code / "reproduce.py"), "--json", str(validation / "public.json")], cwd=code, check=True)
    (out / "answer.json").write_text(json.dumps({"fixed": True}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
