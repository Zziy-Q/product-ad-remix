"""只同步商品换款技能及其两份送审依赖。默认预演，加 --apply 后备份并写入。"""
import argparse
import fcntl
import json
import os
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(".agents/skills/product-replacement")
INTERFACE = Path("项目/接口/送审v1")
SHARED = (INTERFACE / "review_proof.py", INTERFACE / "video_skills.json")
LINKS = {SKILL / "scripts" / p.name: "../../../../" + str(p) for p in SHARED}
VERSIONS = ("V1.0", "v1.1", "v1.2")


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def snapshot(ref):
    files = {}
    for record in git("ls-tree", "-rz", ref, "--", str(SKILL), *map(str, SHARED)).split(b"\0"):
        if not record:
            continue
        meta, name = record.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        path = Path(name.decode())
        if (".." in path.parts or ".git" in path.parts or kind != "blob"
                or not (path.is_relative_to(SKILL) or path in SHARED)):
            raise ValueError(f"超出同步范围 {path}")
        data = git("cat-file", "blob", oid)
        if mode == "120000" and path in LINKS:
            files[path] = data.decode()
        elif mode == "100644" and path.suffix in {".md", ".py", ".json", ".txt"}:
            files[path] = data
        else:
            raise ValueError(f"不能同步此文件 {path}")
    if (any(files.get(link) != value for link, value in LINKS.items())
            or not {SKILL / "SKILL.md", *SHARED} <= files.keys()):
        raise ValueError(f"{ref} 缺少技能入口、送审依赖或固定软链")
    return files


def current(path):
    if path.parent.resolve() != path.parent:
        raise ValueError(f"父目录含软链 {path}")
    if path.is_symlink():
        return os.readlink(path)
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"目标不是普通文件 {path}")
    return path.read_bytes()


def replace(path, old, new):
    if current(path) != old:
        raise ValueError(f"同步期间文件发生变化 {path}")
    if new is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(new)
        temp.chmod(path.stat().st_mode & 0o777 if old is not None else 0o644)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def sync(target, version, apply, backups):
    if (not target.is_absolute() or target.resolve() != target or not target.is_dir()
            or target == ROOT or not backups.is_absolute() or backups.resolve() != backups
            or backups.is_relative_to(target)):
        raise ValueError("使用真实绝对目录，备份须在目标仓外")
    tags = git("tag", "--list", *VERSIONS).decode().splitlines()
    refs = {name: "refs/tags/" + name for name in VERSIONS if name in tags}
    if not set(VERSIONS[:-1]) <= refs.keys():
        raise ValueError("缺少历史版本，请先取回 V1.0 和 v1.1 标签")
    if version == "HEAD" or VERSIONS[-1] not in refs:
        refs["HEAD"] = "HEAD"
    if version not in refs:
        raise ValueError(f"缺少 {version} 标签，开发时请明确指定 HEAD")
    snapshots = {name: snapshot(ref) for name, ref in refs.items()}
    desired = snapshots[version]
    managed = set().union(*snapshots.values())
    print(f"目标版本 {version}，发布依据 {refs[version]}")
    changes = {}
    for name in sorted(managed):
        before = current(target / name)
        if not any(before == files.get(name) for files in snapshots.values()):
            raise ValueError(f"文件偏离已知版本，请先保留本地改动 {name}")
        after = desired.get(name)
        if before != after:
            changes[name] = (before, after)
            print("移除" if after is None else "新增" if before is None else "更新", name)
    print("应用" if apply else "预演", len(changes), "项")
    if not changes or not apply:
        return
    backups.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="product-replacement-", dir=backups))
    print("备份", backup, flush=True)
    for name, (before, _) in changes.items():
        if before is not None:
            (backup / name).parent.mkdir(parents=True, exist_ok=True)
            (backup / name).write_bytes(before)
            if (backup / name).read_bytes() != before:
                raise OSError(f"备份校验失败 {name}")
    record = dict(target=str(target), version=version,
                  added=[str(k) for k, (before, _) in changes.items() if before is None])
    (backup / "changes.json").write_text(json.dumps(record, ensure_ascii=False, indent=2))
    done = []
    try:
        for name, (before, after) in changes.items():
            replace(target / name, before, after)
            done.append(name)
        for name in managed:
            if current(target / name) != desired.get(name):
                raise ValueError(f"复核失败 {name}")
    except BaseException:
        for name in reversed(done):
            before, after = changes[name]
            replace(target / name, after, before)
        raise
    print("已复核全部受管文件及软链")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--version", choices=[*VERSIONS, "HEAD"], required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-dir", type=Path)
    args = parser.parse_args()
    try:
        fd = os.open(args.target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            sync(args.target, args.version, args.apply, args.backup_dir or args.target.parent / "商品换款版本备份")
        finally:
            os.close(fd)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
