# HardTech Atlas MCP 服务

用官方 Python MCP SDK（FastMCP）通过 **stdio** 对外提供只读查询。数据全部来自本仓库已公开的 `data/` 与 `api/`，不含任何非公开材料。

每日 GitHub Actions 流水线**不会**安装本目录依赖，也**不会**调用任何大模型。MCP 只给桌面客户端做查询用。

## 一条命令启动（macOS / Linux）

在已克隆的仓库根目录：

```bash
python3 -m pip install -r mcp/requirements.txt
python3 mcp/server.py
```

不克隆、直接读线上 GitHub Pages 静态 API：

```bash
python3 -m pip install -r mcp/requirements.txt
python3 mcp/server.py --remote
# 等价：HARDTECH_ATLAS_API_URL=https://hao-qi-kk.github.io/hardtech-atlas/api python3 mcp/server.py
```

也可用 `uvx`（需本机已安装 uv）：

```bash
uvx --from mcp --with-requirements mcp/requirements.txt python mcp/server.py
```

若当前目录就是仓库根目录，更简单的写法是：

```bash
uvx --with 'mcp>=1.9,<2' python mcp/server.py
```

## 工具

| 工具 | 作用 |
| --- | --- |
| `list_tracks` | 列出 8 条赛道 |
| `get_track(track_id)` | 赛道概况与节点 |
| `get_node(node_id)` | 节点详情与该节点信号 |
| `search_companies(query, track_id=None)` | 搜索代表公司 / 生态标的 |
| `get_signals(track_id=None, node_id=None, company=None, signal_type=None, since=None, until=None, limit=50)` | 筛选信号 |
| `search(query)` | 跨赛道、节点、公司、信号检索 |

`signal_type` 取值：`funding`、`mass_production_or_design_win`、`tech_breakthrough`、`policy`、`legacy`。

## Claude Desktop

编辑 `~/Library/Application Support/Claude/claude_desktop_config.json`：

```json
{
  "mcpServers": {
    "hardtech-atlas": {
      "command": "python3",
      "args": ["/绝对路径/hardtech-atlas/mcp/server.py"],
      "env": {
        "HARDTECH_ATLAS_ROOT": "/绝对路径/hardtech-atlas"
      }
    }
  }
}
```

不克隆仓库时：

```json
{
  "mcpServers": {
    "hardtech-atlas": {
      "command": "python3",
      "args": ["/绝对路径/hardtech-atlas/mcp/server.py", "--remote"]
    }
  }
}
```

`--remote` 仍需要本机有 `mcp/server.py` 与已安装的 `mcp` 包；数据则从 GitHub Pages 拉取。

## Cursor

在 Cursor Settings → MCP 中新增：

```json
{
  "mcpServers": {
    "hardtech-atlas": {
      "command": "python3",
      "args": ["/绝对路径/hardtech-atlas/mcp/server.py"]
    }
  }
}
```

## 通用 MCP 客户端

- 传输：stdio
- 命令：`python3 /绝对路径/hardtech-atlas/mcp/server.py`
- 可选环境变量：
  - `HARDTECH_ATLAS_ROOT`：本地仓库根目录
  - `HARDTECH_ATLAS_API_URL`：静态 API 根路径，例如 `https://hao-qi-kk.github.io/hardtech-atlas/api`

查询逻辑见 `mcp/query.py`，单元测试不访问网络：

```bash
python3 -m unittest tests.test_mcp_query -v
```
