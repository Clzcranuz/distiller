"""Start a local Distiller workbench."""

import argparse
import webbrowser
from pathlib import Path
from .server import DEFAULT_PORT, make_server


def main():
    parser = argparse.ArgumentParser(description="蒸餾器：本機思想與知識工作台")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "data/jobs",
    )
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port必須介於1與65535。")
    url = f"http://127.0.0.1:{args.port}"
    try:
        server = make_server(args.data_dir, port=args.port)
    except OSError as exc:
        raise SystemExit(f"無法在 {url} 啟動蒸餾器：{exc}") from None
    print("蒸餾器已啟動：" + url, flush=True)
    print("保留此視窗；Control+C停止。資料保留本機。", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止；已保存的工作保留。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
