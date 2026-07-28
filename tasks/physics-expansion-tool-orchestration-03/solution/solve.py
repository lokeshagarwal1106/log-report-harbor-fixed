from pathlib import Path
import shutil
import sys


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
    out.mkdir(parents=True, exist_ok=True)
    code_dir = out / "code"
    code_dir.mkdir(exist_ok=True)
    src = Path(__file__).resolve().parent / "code" / "pipeline.py"
    dst = code_dir / "pipeline.py"
    if src.resolve() != dst.resolve():
        shutil.copyfile(src, dst)
    sys.path.insert(0, str(code_dir))
    from pipeline import run
    run("/home/agent/data", out)


if __name__ == "__main__":
    main()
