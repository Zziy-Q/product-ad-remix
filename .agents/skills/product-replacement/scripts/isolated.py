"""在 macOS 限读环境运行独立复测的本地生产步骤。"""
import json
import subprocess
import sys
from pathlib import Path

import production as p


def literal(path):
    return json.dumps(str(path), ensure_ascii=False)


def run(root, batch, tool, args):
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").is_file():
        raise ValueError("本机缺少 macOS 沙箱，无法执行隔离复测")
    if tool not in ("timeline", "workflow", "production", "local_replica", "creative_routes"):
        raise ValueError("未登记的复测工具")
    root = Path(root).resolve()
    folder = root / "batches" / p.ident(batch)
    if folder.resolve() != folder:
        raise ValueError("复测目录不能是软链")
    if p.read_json(folder / "batch.json")["kind"] != "retest":
        raise ValueError("仅限独立复测批次")
    scripts = Path(__file__).resolve().parent
    reads = [f'(subpath {literal(folder)})', f'(literal {literal(scripts)})']
    files = [root / "project.json", *(scripts / (n + ".py") for n in ("production", "timeline", "workflow", "review_proof", "local_replica", "creative_routes"))]
    files.extend([p.proof.CATALOG.parent, Path(p.proof.__file__).resolve()])
    if tool == "production" and args and args[0] in ("export", "select"):
        files.append(p.VIDEO_SKILLS.resolve())
    reads.extend(f'(literal {literal(x)})' for x in files)
    policy = f"""(version 1)
    (allow default)
    (deny network*)
    (deny file-read-data (subpath "/Users") (subpath "/Volumes") (subpath "/private/tmp")
          (subpath "/private/var/folders") (subpath "/private/var/root"))
    (deny file-write*)
    (allow file-read-data {' '.join(reads)})
    (allow file-write* (subpath {literal(folder)}) (literal "/dev/null"))
    """
    env = {"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "HOME": str(folder),
           "TMPDIR": str(folder), "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "en_US.UTF-8"}
    command = ["/usr/bin/sandbox-exec", "-p", policy, "/Library/Developer/CommandLineTools/usr/bin/python3", "-B", "-I", "-c",
               "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_path(sys.argv.pop(1),run_name='__main__')",
               str(scripts), str(scripts / (tool + ".py"))]
    if tool in ("workflow", "production"):
        command.extend([args[0], str(root), batch, *args[1:]])
    else:
        command.extend([str(root), batch, *args])
    return subprocess.run(command, cwd=folder, env=env, check=True, capture_output=True, text=True).stdout


if __name__ == "__main__":
    if len(sys.argv) < 5:
        raise SystemExit("用法 isolated.py 项目目录 批次 工具 参数…")
    try:
        print(run(*sys.argv[1:4], sys.argv[4:]))
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.stderr)
