#!/usr/bin/env python3
"""HardTech Atlas MCP server（stdio）。依赖官方 mcp SDK 的 FastMCP。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from query import DEFAULT_API_URL, make_store  # noqa: E402

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "缺少 mcp 包。请先执行: pip install -r mcp/requirements.txt\n"
        f"ImportError: {exc}"
    ) from exc


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)


def build_server(store) -> FastMCP:
    mcp = FastMCP(
        "hardtech-atlas",
        instructions=(
            "查询 HardTech Atlas 公开产业链图谱：赛道、节点、代表/生态公司与四类硬信号。"
            "数据来自本地仓库或 GitHub Pages 静态 JSON API。"
        ),
    )

    @mcp.tool()
    def list_tracks() -> str:
        """列出全部硬科技赛道及节点数量。"""
        return _json(store.list_tracks())

    @mcp.tool()
    def get_track(track_id: str) -> str:
        """按 track_id 返回赛道概况与节点列表。"""
        return _json(store.get_track(track_id))

    @mcp.tool()
    def get_node(node_id: str) -> str:
        """按 node_id 返回节点详情及其公开信号。"""
        return _json(store.get_node(node_id))

    @mcp.tool()
    def search_companies(query: str, track_id: str | None = None) -> str:
        """按名称、代码或 ticker 搜索代表公司与生态扩展标的。"""
        return _json(store.search_companies(query, track_id))

    @mcp.tool()
    def get_signals(
        track_id: str | None = None,
        node_id: str | None = None,
        company: str | None = None,
        signal_type: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
    ) -> str:
        """筛选公开信号。signal_type 可为 funding / mass_production_or_design_win / tech_breakthrough / policy / legacy。"""
        return _json(store.get_signals(track_id, node_id, company, signal_type, since, until, limit))

    @mcp.tool()
    def search(query: str) -> str:
        """在赛道、节点、公司与信号标题/摘要中做公开信息检索。"""
        return _json(store.search(query))

    return mcp


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="HardTech Atlas MCP server (stdio)")
    p.add_argument("--root", default=None, help="本地仓库根目录（默认：本文件上一级）")
    p.add_argument("--api-url", default=None, help=f"远程静态 API 根路径，例如 {DEFAULT_API_URL}")
    p.add_argument("--remote", action="store_true", help="使用默认 GitHub Pages API，无需克隆仓库")
    return p.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    api_url = args.api_url
    if args.remote and not api_url:
        api_url = DEFAULT_API_URL
    if api_url:
        os.environ["HARDTECH_ATLAS_API_URL"] = api_url
    store = make_store(root=args.root, api_url=api_url)
    build_server(store).run(transport="stdio")


if __name__ == "__main__":
    main()
