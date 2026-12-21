"""重建站点并重新部署到同一个云端站点（URL 不变）。

用法：python scripts/deploy_site.py
流程：build_site.py 重建 index.html -> 复制到临时目录 -> 部署到固定 Site -> 等待上线 -> 打印地址
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE_ID = "37pxoe42jt6g70ml0ax"
SITE_URL = "https://37pxoe42jt6g70ml0ax.traesite.cn"
_PLUGIN_ROOT = Path.home() / ".trae-cn" / "plugins" / "trae-remote-official" / "deployment"


def _find_cli() -> Path:
    """插件会随版本升级换目录，这里按版本号从高到低找实际存在的 exe。"""
    rel = Path("skills") / "deployment" / "bin" / "win32-x64" / "trae-deploy.exe"
    cands = [d / rel for d in _PLUGIN_ROOT.glob("*") if (d / rel).exists()]
    if not cands:
        return _PLUGIN_ROOT / "0.0.58" / rel
    return sorted(cands, key=lambda p: p.parts[-6], reverse=True)[0]


CLI = _find_cli()
APP_TAGS = "101,123,156"


def cli(args):
    """调用部署 CLI，返回 data 字段；失败直接退出。"""
    # cmd.exe 的 /s /c 需要整体再包一层引号，路径含空格时才不会被拆开
    inner = 'cmd.exe /d /s /c ""{}" {}"'.format(CLI, args)
    proc = subprocess.run(
        inner,
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out = (proc.stdout or "").strip()
    try:
        payload = json.loads(out)
    except json.JSONDecodeError:
        print("CLI 输出无法解析：", out or proc.stderr)
        sys.exit(1)
    if not payload.get("ok"):
        err = payload.get("error") or {}
        print("部署失败：[{}] {}".format(err.get("code"), err.get("message")))
        sys.exit(1)
    return payload.get("data") or {}


def deploy() -> str:
    """上传现有 site/index.html 并等待上线，返回访问地址。供 pipeline 复用。"""
    index = ROOT / "site" / "index.html"
    if not index.exists() or index.stat().st_size == 0:
        raise RuntimeError("site/index.html 不存在或为空")

    src = Path(tempfile.mkdtemp(prefix="trae-deploy-"))
    try:
        (src / "public").mkdir()
        shutil.copy2(index, src / "public" / "index.html")
        (src / "exec.json").write_text("{}", encoding="ascii")

        created = cli(
            'deployments create --site-id {} --title "更新：兽医博士求职信息站" '
            '--description "来源：本地项目 site/index.html 重新构建的自包含静态页面，'
            '更新 8 个页面的数据与前端改动。" --type static-web --source-dir "{}" '
            '--execution-config "{}" --app-tags {}'.format(
                SITE_ID, src, src / "exec.json", APP_TAGS
            )
        )
        dep_id = created.get("deployment_id")
        print("    deployment_id =", dep_id)

        waited = cli("deployments wait --deployment-id {} --timeout-seconds 300".format(dep_id))
        dep = waited.get("deployment") or {}
        if dep.get("status") != 9:
            raise RuntimeError("部署未成功，状态码 {}，请查看 logs".format(dep.get("status")))
        print("    上线成功，耗时 {} 秒".format(waited.get("elapsed_seconds")))
        return SITE_URL
    finally:
        shutil.rmtree(src, ignore_errors=True)


def main():
    print("1/3 重建站点 ...")
    build = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_site.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    print((build.stdout or "").strip() or (build.stderr or "").strip())
    if build.returncode != 0:
        sys.exit("构建失败，已中止部署")

    print("2/3 上传并部署 ...")
    try:
        url = deploy()
    except RuntimeError as exc:
        sys.exit(str(exc))
    print("3/3 完成，访问地址（所有人可见）：", url)


if __name__ == "__main__":
    main()
